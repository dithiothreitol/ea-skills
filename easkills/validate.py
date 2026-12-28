"""Deterministic validation of the model DSL.

Three layers, in order (docs/BLUEPRINT.md AD-05):

1. **Schema**   -- every YAML fragment against the generated JSON Schema.
2. **Integrity** -- identifiers, references, provenance verified against real source
   text, ownership and review metadata.
3. **Semantics** -- the ArchiMate 3.2 permitted-relationship matrix, structural
   cycles, naming conventions and a starter set of EA smells.

No language model is involved in any check here. That is the point: relationship
semantics is the weakest part of LLM model generation, so it is decided by the
vendored oracle instead.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable

from jsonschema import Draft202012Validator

from . import dsl, genschema, oracle, org, textfold, ui

SEVERITY_ERROR = "error"
SEVERITY_WARNING = "warning"
SEVERITY_INFO = "info"

_PLACEHOLDER_RE = re.compile(r"\b(tbd|todo|tba|xxx|fixme|\?\?\?)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Finding:
    code: str
    severity: str
    message: str
    file: str = ""
    locator: str = ""
    concept: str = ""

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    def render(self) -> str:
        where = self.file or "-"
        if self.locator:
            where = f"{where}:{self.locator}"
        subject = f" [{self.concept}]" if self.concept else ""
        return (
            f"{ui.severity(f'{self.severity.upper():<7}')} {ui.bold(self.code)}  "
            f"{ui.dim(where)}{ui.cyan(subject)}\n         {self.message}"
        )


@dataclass
class Report:
    root: Path
    zone: str
    findings: list[Finding] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == SEVERITY_ERROR]

    @property
    def warnings(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == SEVERITY_WARNING]

    @property
    def ok(self) -> bool:
        return not self.errors

    def as_dict(self) -> dict[str, Any]:
        return {
            "root": str(self.root),
            "zone": self.zone,
            "ok": self.ok,
            "counts": self.counts,
            "summary": {
                "errors": len(self.errors),
                "warnings": len(self.warnings),
                "info": sum(1 for f in self.findings if f.severity == SEVERITY_INFO),
            },
            "findings": [f.as_dict() for f in self.findings],
        }

    def render(self) -> str:
        lines = [
            ui.bold(f"EA model validation -- zone '{self.zone}' at {self.root}"),
            ui.dim(
                f"ArchiMate oracle {oracle.matrix_version()}; "
                f"{self.counts.get('elements', 0)} elements, "
                f"{self.counts.get('relationships', 0)} relationships, "
                f"{self.counts.get('views', 0)} views"
            ),
            "",
        ]
        if not self.findings:
            lines.append(ui.dim("No findings."))
        else:
            for finding in self.findings:
                lines.append(finding.render())
        lines += ["", ui.verdict(self.ok, len(self.errors), len(self.warnings))]
        return "\n".join(lines)


def _rel(root: Path, path: Path | None) -> str:
    if path is None:
        return ""
    try:
        return str(path.relative_to(root)).replace("\\", "/")
    except ValueError:
        return str(path).replace("\\", "/")


def _normalize(text: str) -> str:
    """The matcher's form: folded (``textfold``), whitespace collapsed, case folded."""
    return textfold.normalize(text)


class SourceIndex:
    """Every source file read and normalized once per run, however many quotes cite it.

    The matcher used to normalize the whole source again for every quote: on a 3000-element
    repository citing one inventory, 46.7 of 69.7 seconds of ``validate`` went to producing
    the same string 9042 times (measured 2026-11-10). A gate that slow is a gate a hook
    cannot afford to run after every write -- and a gate nobody runs reports nothing.
    """

    def __init__(self) -> None:
        self._texts: dict[Path, str | None] = {}

    def normalized(self, path: Path) -> str | None:
        """The matcher's form of the file at ``path``, or None if it is not a file."""
        if path not in self._texts:
            self._texts[path] = (
                _normalize(path.read_text(encoding="utf-8", errors="replace")) if path.is_file() else None
            )
        return self._texts[path]


def _quote_match(haystack_norm: str, quote_norm: str, threshold: float) -> str:
    """Return ``exact``, ``approx`` or ``missing`` for a provenance quote."""
    if not quote_norm:
        return "missing"
    if quote_norm in haystack_norm:
        return "exact"
    span = len(quote_norm)
    if span > len(haystack_norm):
        ratio = difflib.SequenceMatcher(None, quote_norm, haystack_norm).ratio()
        return "approx" if ratio >= threshold else "missing"
    step = max(1, span // 4)
    last_start = len(haystack_norm) - span
    best = 0.0
    # A quarter-span stride misaligns a real quote by up to span/8 (~12.5%), capping its
    # unaligned ratio around 0.875. When a coarse window shows a plausible match, align
    # once to the largest matching block instead of narrowing the stride across the whole
    # file -- keeping missing quotes strictly O(len(haystack) / step).
    refine_floor = max(0.0, threshold - 0.18)
    matcher = difflib.SequenceMatcher()
    matcher.set_seq2(quote_norm)
    starts = list(range(0, last_start + 1, step))
    if not starts or starts[-1] != last_start:
        starts.append(last_start)
    for start in starts:
        window = haystack_norm[start : start + span]
        matcher.set_seq1(window)
        if matcher.real_quick_ratio() < refine_floor or matcher.quick_ratio() < refine_floor:
            continue
        ratio = matcher.ratio()
        best = max(best, ratio)
        if best >= threshold:
            return "approx"
        if ratio >= refine_floor:
            blocks = matcher.get_matching_blocks()
            anchor = max((b for b in blocks if b.size > 0), key=lambda b: b.size, default=None)
            if anchor is not None and anchor.a != anchor.b:
                aligned = max(0, min(last_start, start + anchor.a - anchor.b))
                if aligned != start:
                    matcher.set_seq1(haystack_norm[aligned : aligned + span])
                    best = max(best, matcher.ratio())
                    if best >= threshold:
                        return "approx"
    return "approx" if best >= threshold else "missing"


def _iter_concepts(model: dsl.Model) -> Iterable[dsl.Concept]:
    yield from model.elements.values()
    yield from model.relationships.values()


# --------------------------------------------------------------------------- layer 0


def check_oracle() -> list[Finding]:
    findings: list[Finding] = []
    try:
        results = oracle.verify_checksums()
    except oracle.OracleError as exc:
        return [Finding("ORACLE001", SEVERITY_ERROR, str(exc))]
    for result in results:
        if not result.actual:
            findings.append(
                Finding("ORACLE001", SEVERITY_ERROR, f"vendored oracle file is missing: {result.name}")
            )
        elif not result.ok:
            findings.append(
                Finding(
                    "ORACLE001",
                    SEVERITY_ERROR,
                    f"vendored oracle file {result.name} does not match its pinned SHA-256 "
                    f"(expected {result.expected[:16]}..., got {result.actual[:16]}...). "
                    "Re-pin deliberately with 'python -m easkills pin-oracle' after reviewing the change.",
                )
            )
    try:
        version = oracle.matrix_version()
    except (oracle.OracleError, Exception) as exc:
        if not any(f.code == "ORACLE001" for f in findings):
            findings.append(Finding("ORACLE001", SEVERITY_ERROR, f"cannot read relationship matrix: {exc}"))
        return findings
    if version != "3.2":
        findings.append(
            Finding("ORACLE002", SEVERITY_WARNING, f"relationship matrix declares ArchiMate {version}, expected 3.2")
        )
    try:
        missing = oracle.unmapped_layers()
    except (oracle.OracleError, Exception) as exc:
        if not any(f.code == "ORACLE001" for f in findings):
            findings.append(Finding("ORACLE001", SEVERITY_ERROR, f"cannot inspect oracle layers: {exc}"))
        return findings
    if missing:
        findings.append(
            Finding("ORACLE003", SEVERITY_WARNING, f"concepts without a layer assignment: {', '.join(sorted(missing))}")
        )
    return findings


# --------------------------------------------------------------------------- layer 1


def check_schema(root: Path, documents: list[dsl.Document], schema: dict[str, Any]) -> list[Finding]:
    findings: list[Finding] = []
    validator = Draft202012Validator(schema)
    for doc in documents:
        rel = _rel(root, doc.path)
        if doc.parse_error:
            findings.append(Finding("SCHEMA000", SEVERITY_ERROR, f"cannot read file: {doc.parse_error}", file=rel))
            continue
        if doc.data is None:
            continue
        for error in sorted(validator.iter_errors(doc.data), key=lambda e: [str(p) for p in e.absolute_path]):
            locator = "/".join(str(p) for p in error.absolute_path) or "(root)"
            findings.append(Finding("SCHEMA001", SEVERITY_ERROR, error.message, file=rel, locator=locator))
    return findings


def check_config(model: dsl.Model) -> list[Finding]:
    """``ea.config.yaml`` values that other rules depend on must be usable.

    Two keys decide how strict this gate is, and one pair of keys decides which files
    provenance may cite. A bad value there used to raise straight out of the check --
    a gate that crashes reports nothing at all, so it is a finding instead, with the
    documented default applied so the rest of the run still means something.
    """
    findings: list[Finding] = []
    rel_config = dsl.CONFIG_FILENAME
    _loaded, config_error = dsl.load_config_checked(model.root)
    if config_error:
        findings.append(
            Finding(
                "SCHEMA002",
                SEVERITY_ERROR,
                f"{config_error} -- falling back to defaults",
                file=rel_config,
                locator="(root)",
            )
        )
        return findings
    hand_checked: set[str] = set()
    for key, default, minimum, maximum in (
        ("stalenessDays", 365, 1, None),
        ("quoteMatchThreshold", 0.90, 0.0, 1.0),
    ):
        _value, problem = dsl.config_number(model.config, key, default, minimum=minimum, maximum=maximum)
        if problem:
            hand_checked.add(key)
            findings.append(
                Finding(
                    "SCHEMA002",
                    SEVERITY_ERROR,
                    f"{problem} -- falling back to the default {default!r}",
                    file=rel_config,
                    locator=key,
                )
            )

    # The generated schema owns *shape*: which keys exist, their types, and the cost
    # model's rate vocabulary. Unknown keys are errors here, unlike an element's open
    # property map -- a model's own property keys are the organisation's business, but a
    # tooling key this tooling does not read is always a typo, and the failure is silent
    # (`stalenessDay` leaves the 365-day default in place and the repository looks fresh).
    # A key the two checks above already reported is skipped: one typo, one finding.
    for error in sorted(
        Draft202012Validator(genschema.load_config_schema()).iter_errors(model.config),
        key=lambda e: [str(p) for p in e.absolute_path],
    ):
        locator = "/".join(str(p) for p in error.absolute_path) or "(root)"
        if locator in hand_checked:
            continue
        findings.append(Finding("SCHEMA002", SEVERITY_ERROR, error.message, file=rel_config, locator=locator))
    root = model.root.resolve()
    for key, default in (("factsRoot", "."), ("sourcesDir", "facts/sources")):
        directory = (model.root / str(model.config.get(key, default))).resolve()
        if not directory.is_relative_to(root):
            findings.append(
                Finding(
                    "SCHEMA002",
                    SEVERITY_ERROR,
                    f"{key} resolves outside the repository: {directory} -- sources and their "
                    "citations must live where a reviewer can read them",
                    file=rel_config,
                    locator=key,
                )
            )
    return findings


def check_identifiers(model: dsl.Model) -> list[Finding]:
    findings: list[Finding] = []
    for key, first, second in model.duplicate_ids:
        findings.append(
            Finding(
                "ID001",
                SEVERITY_ERROR,
                f"duplicate identifier '{key}' also defined in {_rel(model.root, first)}",
                file=_rel(model.root, second),
                concept=key,
            )
        )
    shared = set(model.elements) & set(model.relationships)
    for key in sorted(shared):
        findings.append(
            Finding("ID002", SEVERITY_ERROR, f"identifier '{key}' is used by both an element and a relationship", concept=key)
        )
    return findings


def check_references(model: dsl.Model) -> list[Finding]:
    findings: list[Finding] = []
    for relationship in model.relationships.values():
        rel_file = _rel(model.root, relationship.source_path)
        for role, ref in (("source", relationship.source), ("target", relationship.target)):
            if ref not in model.elements:
                findings.append(
                    Finding(
                        "REF001",
                        SEVERITY_ERROR,
                        f"relationship {role} '{ref}' does not resolve to an element in this zone",
                        file=rel_file,
                        locator=relationship.locator,
                        concept=relationship.id,
                    )
                )
    for view in model.views.values():
        view_file = _rel(model.root, view.source_path)
        for ref in view.include:
            if ref not in model.elements:
                findings.append(
                    Finding(
                        "REF002",
                        SEVERITY_ERROR,
                        f"view includes unknown element '{ref}'",
                        file=view_file,
                        locator=view.locator,
                        concept=view.id,
                    )
                )
        if not view.include:
            findings.append(
                Finding(
                    "REF003",
                    SEVERITY_WARNING,
                    "view has no elements to show",
                    file=view_file,
                    locator=view.locator,
                    concept=view.id,
                )
            )
    return findings


def check_provenance(model: dsl.Model) -> list[Finding]:
    """Verify traceability mechanically: quotes must exist in the cited source.

    A provenance item is either a direct citation (``file`` + ``quote``) or a
    reference to a fact in the register (``fact:``). Fact references are resolved
    and the *fact's* quotes re-verified here, so the chain from model concept to
    source text stays mechanical even if the register was edited after intake.
    """
    from . import facts as facts_mod  # local import: facts.py imports Finding from here

    findings: list[Finding] = []
    threshold, _problem = dsl.config_number(
        model.config, "quoteMatchThreshold", 0.90, minimum=0.0, maximum=1.0
    )  # a bad value is reported by check_config; here the default keeps the gate running
    facts_root = model.facts_root()
    sources = SourceIndex()
    register, _register_docs, _entities_doc = facts_mod.load(model.root)

    def verify_quote(concept: dsl.Concept, file: str, quote: str, via: str = "") -> None:
        rel_file = _rel(model.root, concept.source_path)
        suffix = f" (via fact '{via}')" if via else ""
        source_path, problem = dsl.resolve_provenance_file(model.root, facts_root, file)
        if source_path is None:
            findings.append(
                Finding(
                    "PROV008",
                    SEVERITY_ERROR,
                    f"provenance file {file!r} {problem}{suffix} -- a quote verified against a file "
                    "outside this repository is traceability nobody can review",
                    file=rel_file,
                    locator=concept.locator,
                    concept=concept.id,
                )
            )
            return
        haystack = sources.normalized(source_path)
        if haystack is None:
            findings.append(
                Finding(
                    "PROV002",
                    SEVERITY_ERROR,
                    f"provenance source file not found: {file}{suffix}",
                    file=rel_file,
                    locator=concept.locator,
                    concept=concept.id,
                )
            )
            return
        verdict = _quote_match(haystack, _normalize(quote), threshold)
        if verdict == "missing":
            findings.append(
                Finding(
                    "PROV003",
                    SEVERITY_ERROR,
                    f"provenance quote not found in {file}: {quote[:80]!r}{suffix} -- "
                    "a citation that cannot be located is a fabricated citation",
                    file=rel_file,
                    locator=concept.locator,
                    concept=concept.id,
                )
            )
        elif verdict == "approx":
            findings.append(
                Finding(
                    "PROV004",
                    SEVERITY_WARNING,
                    f"provenance quote matches {file} only approximately{suffix}; quote verbatim text",
                    file=rel_file,
                    locator=concept.locator,
                    concept=concept.id,
                )
            )

    for concept in _iter_concepts(model):
        rel_file = _rel(model.root, concept.source_path)
        if not concept.provenance:
            if not concept.assumed:
                findings.append(
                    Finding(
                        "PROV001",
                        SEVERITY_ERROR,
                        "no provenance and not marked 'assumed: true' -- every concept must be "
                        "traceable to a source or explicitly declared an assumption",
                        file=rel_file,
                        locator=concept.locator,
                        concept=concept.id,
                    )
                )
            elif not concept.rationale:
                findings.append(
                    Finding(
                        "PROV005",
                        SEVERITY_ERROR,
                        "marked 'assumed: true' but no rationale given",
                        file=rel_file,
                        locator=concept.locator,
                        concept=concept.id,
                    )
                )
            else:
                findings.append(
                    Finding(
                        "PROV006",
                        SEVERITY_INFO,
                        f"assumed, pending confirmation: {concept.rationale}",
                        file=rel_file,
                        locator=concept.locator,
                        concept=concept.id,
                    )
                )
            continue

        for provenance in concept.provenance:
            if provenance.fact:
                fact = register.facts.get(provenance.fact)
                if fact is None:
                    findings.append(
                        Finding(
                            "PROV007",
                            SEVERITY_ERROR,
                            f"provenance references fact '{provenance.fact}' which is not in the "
                            "fact register (facts/register/)",
                            file=rel_file,
                            locator=concept.locator,
                            concept=concept.id,
                        )
                    )
                    continue
                if fact.confidence == "contested":
                    findings.append(
                        Finding(
                            "PROV009",
                            SEVERITY_INFO,
                            f"cites contested fact '{fact.id}' (contradicts "
                            f"{', '.join(sorted(fact.contests)) or 'another source'}) -- the sources "
                            "disagree and this model follows one side; that is a decision, and it is "
                            "listed as an open question until someone confirms it",
                            file=rel_file,
                            locator=concept.locator,
                            concept=concept.id,
                        )
                    )
                for fact_provenance in fact.provenance:
                    verify_quote(concept, fact_provenance.file, fact_provenance.quote, via=fact.id)
                continue
            verify_quote(concept, provenance.file, provenance.quote)

    from . import anchors  # local: anchors imports Finding from here

    findings += anchors.unanchored_elements(model, register)  # PROV010 (D10)
    return findings


def check_governance_metadata(model: dsl.Model, today: date | None = None) -> list[Finding]:
    """Ownership and review recency: the documented mitigations for repository rot."""
    findings: list[Finding] = []
    approved = model.zone == "approved"
    severity = SEVERITY_ERROR if approved else SEVERITY_WARNING
    # A malformed value is reported by check_config; use the documented default here.
    staleness_days, _problem = dsl.config_number(model.config, "stalenessDays", 365, minimum=1)
    today = today or date.today()
    org_catalog = org.load(model.root)
    if org_catalog.exists:
        org_rel = org.ORG_RELATIVE.as_posix()
        if org_catalog.parse_error:
            findings.append(Finding("SCHEMA000", SEVERITY_ERROR, org_catalog.parse_error, file=org_rel))
        for locator, message in org_catalog.schema_errors:
            findings.append(Finding("SCHEMA001", SEVERITY_ERROR, message, file=org_rel, locator=locator))
    check_org = org_catalog.exists and not org_catalog.parse_error and not org_catalog.schema_errors

    for element in model.elements.values():
        rel_file = _rel(model.root, element.source_path)
        if not element.owner:
            findings.append(
                Finding(
                    "GOV001",
                    severity,
                    "no owner assigned -- unowned content is what makes an EA repository go stale",
                    file=rel_file,
                    locator=element.locator,
                    concept=element.id,
                )
            )
        if check_org:
            for field_name, raw_owner in (
                ("owner", element.owner),
                ("businessOwner", element.properties.get("businessOwner", "")),
                ("technicalOwner", element.properties.get("technicalOwner", "")),
                ("dataSteward", element.properties.get("dataSteward", "")),
            ):
                if raw_owner and not org_catalog.matches(raw_owner):
                    findings.append(
                        Finding(
                            "GOV006",
                            SEVERITY_WARNING,
                            f"{field_name} '{raw_owner}' is not listed in {org.ORG_RELATIVE.as_posix()} -- "
                            "add the team or alias there, or assign a recognised owner",
                            file=rel_file,
                            locator=element.locator,
                            concept=element.id,
                        )
                    )
        if not element.last_reviewed:
            findings.append(
                Finding(
                    "GOV002",
                    severity,
                    "no lastReviewed date",
                    file=rel_file,
                    locator=element.locator,
                    concept=element.id,
                )
            )
            continue
        try:
            reviewed = datetime.strptime(element.last_reviewed, "%Y-%m-%d").date()
        except ValueError:
            findings.append(
                Finding(
                    "GOV003",
                    SEVERITY_ERROR,
                    f"lastReviewed is not a valid ISO date: {element.last_reviewed!r}",
                    file=rel_file,
                    locator=element.locator,
                    concept=element.id,
                )
            )
            continue
        age = (today - reviewed).days
        if age > staleness_days:
            findings.append(
                Finding(
                    "GOV004",
                    SEVERITY_WARNING,
                    f"not reviewed for {age} days (threshold {staleness_days})",
                    file=rel_file,
                    locator=element.locator,
                    concept=element.id,
                )
            )
        elif reviewed > today:
            findings.append(
                Finding(
                    "GOV005",
                    SEVERITY_WARNING,
                    f"lastReviewed is in the future: {element.last_reviewed}",
                    file=rel_file,
                    locator=element.locator,
                    concept=element.id,
                )
            )
    return findings


# --------------------------------------------------------------------------- layer 2


def check_relationship_matrix(model: dsl.Model) -> list[Finding]:
    """The flagship check: is this relationship permitted by ArchiMate 3.2 at all?"""
    findings: list[Finding] = []
    for relationship in model.relationships.values():
        source = model.elements.get(relationship.source)
        target = model.elements.get(relationship.target)
        if source is None or target is None:
            continue  # already reported as REF001
        allowed = oracle.allowed_relationships(source.type, target.type)
        if relationship.type in allowed:
            continue
        hint = ", ".join(sorted(allowed)) if allowed else "none"
        reverse = oracle.allowed_relationships(target.type, source.type)
        extra = ""
        if relationship.type in reverse:
            extra = " -- it is permitted in the opposite direction, so the endpoints are probably swapped"
        findings.append(
            Finding(
                "REL001",
                SEVERITY_ERROR,
                f"{relationship.type} from {source.type} '{source.id}' to {target.type} '{target.id}' "
                f"is not permitted by the ArchiMate {oracle.matrix_version()} relationship matrix. "
                f"Permitted here: {hint}{extra}",
                file=_rel(model.root, relationship.source_path),
                locator=relationship.locator,
                concept=relationship.id,
            )
        )
    return findings


def check_structural_cycles(model: dsl.Model) -> list[Finding]:
    """Composition and aggregation must form a hierarchy, never a cycle."""
    findings: list[Finding] = []
    graph: dict[str, list[tuple[str, dsl.Relationship]]] = {}
    for relationship in sorted(model.relationships.values(), key=lambda r: r.id):
        if relationship.type not in {"Composition", "Aggregation"}:
            continue
        if relationship.source not in model.elements or relationship.target not in model.elements:
            continue
        graph.setdefault(relationship.source, []).append((relationship.target, relationship))

    WHITE, GREY, BLACK = 0, 1, 2
    colour: dict[str, int] = {}
    reported: set[frozenset[str]] = set()

    def walk(node: str, trail: list[str]) -> None:
        colour[node] = GREY
        for neighbour, relationship in graph.get(node, []):
            state = colour.get(neighbour, WHITE)
            if state == GREY:
                cycle = trail[trail.index(neighbour) :] + [neighbour] if neighbour in trail else [node, neighbour]
                signature = frozenset(cycle)
                if signature not in reported:
                    reported.add(signature)
                    findings.append(
                        Finding(
                            "REL002",
                            SEVERITY_ERROR,
                            f"{relationship.type} closes a structural cycle: " + " -> ".join(cycle)
                            + " -- composition and aggregation must form a hierarchy",
                            file=_rel(model.root, relationship.source_path),
                            locator=relationship.locator,
                            concept=relationship.id,
                        )
                    )
            elif state == WHITE:
                walk(neighbour, trail + [neighbour])
        colour[node] = BLACK

    for node in sorted(graph):
        if colour.get(node, WHITE) == WHITE:
            walk(node, [node])
    return findings


def check_duplicate_relationships(model: dsl.Model) -> list[Finding]:
    findings: list[Finding] = []
    seen: dict[tuple[str, str, str], str] = {}
    for relationship in sorted(model.relationships.values(), key=lambda r: r.id):
        if relationship.type == "Association" and not relationship.is_directed:
            left, right = sorted((relationship.source, relationship.target))
            key = (relationship.type, left, right)
        else:
            key = (relationship.type, relationship.source, relationship.target)
        if key in seen:
            findings.append(
                Finding(
                    "REL003",
                    SEVERITY_WARNING,
                    f"duplicates relationship '{seen[key]}' ({relationship.type} "
                    f"{relationship.source} -> {relationship.target})",
                    file=_rel(model.root, relationship.source_path),
                    locator=relationship.locator,
                    concept=relationship.id,
                )
            )
        else:
            seen[key] = relationship.id
    return findings


def check_junctions(model: dsl.Model) -> list[Finding]:
    """REL004: ArchiMate 3.2 Junction semantics (type consistency, degree >= 2, end-to-end legality)."""
    findings: list[Finding] = []
    junctions = sorted((e for e in model.elements.values() if e.type == "Junction"), key=lambda e: e.id)
    if not junctions:
        return findings
    incoming: dict[str, list[dsl.Relationship]] = {j.id: [] for j in junctions}
    outgoing: dict[str, list[dsl.Relationship]] = {j.id: [] for j in junctions}
    for rel in sorted(model.relationships.values(), key=lambda r: r.id):
        if rel.target in incoming and rel.source in model.elements:
            incoming[rel.target].append(rel)
        if rel.source in outgoing and rel.target in model.elements:
            outgoing[rel.source].append(rel)
    for junction in junctions:
        inc = incoming[junction.id]
        out = outgoing[junction.id]
        incident = inc + out
        rel_file = _rel(model.root, junction.source_path)
        if len(incident) < 2:
            findings.append(
                Finding(
                    "REL004",
                    SEVERITY_ERROR,
                    f"Junction '{junction.id}' has {len(incident)} incident relationship(s) -- "
                    "a junction must connect at least two relationships",
                    file=rel_file,
                    locator=junction.locator,
                    concept=junction.id,
                )
            )
            continue
        rel_types = sorted({r.type for r in incident})
        if len(rel_types) > 1:
            findings.append(
                Finding(
                    "REL004",
                    SEVERITY_ERROR,
                    f"Junction '{junction.id}' mixes relationship types ({', '.join(rel_types)}) -- "
                    "ArchiMate 3.2 requires all relationships attached to a junction to share one type",
                    file=rel_file,
                    locator=junction.locator,
                    concept=junction.id,
                )
            )
            continue
        rel_type = rel_types[0]
        for in_rel in inc:
            src = model.elements.get(in_rel.source)
            if src is None or src.type == "Junction":
                continue
            for out_rel in out:
                tgt = model.elements.get(out_rel.target)
                if tgt is None or tgt.type == "Junction":
                    continue
                if rel_type not in oracle.allowed_relationships(src.type, tgt.type):
                    findings.append(
                        Finding(
                            "REL004",
                            SEVERITY_ERROR,
                            f"Junction '{junction.id}' routes {rel_type} from {src.type} '{src.id}' "
                            f"to {tgt.type} '{tgt.id}', which is not permitted by the ArchiMate "
                            f"{oracle.matrix_version()} relationship matrix",
                            file=rel_file,
                            locator=junction.locator,
                            concept=junction.id,
                        )
                    )
    return findings


_NO_SELF_LOOP_TYPES = frozenset(
    {"Specialization", "Realization", "Serving", "Assignment", "Composition", "Aggregation"}
)


def check_specialization_and_self_loops(model: dsl.Model) -> list[Finding]:
    """REL005: Specialization must be acyclic, and structural/realization/serving/assignment edges cannot self-loop."""
    findings: list[Finding] = []
    spec_graph: dict[str, list[tuple[str, dsl.Relationship]]] = {}
    for rel in sorted(model.relationships.values(), key=lambda r: r.id):
        if rel.source not in model.elements or rel.target not in model.elements:
            continue
        if rel.source == rel.target and rel.type in _NO_SELF_LOOP_TYPES:
            findings.append(
                Finding(
                    "REL005",
                    SEVERITY_ERROR,
                    f"{rel.type} self-loop on '{rel.source}' -- an element cannot have {rel.type} to itself",
                    file=_rel(model.root, rel.source_path),
                    locator=rel.locator,
                    concept=rel.id,
                )
            )
            continue
        if rel.type == "Specialization":
            spec_graph.setdefault(rel.source, []).append((rel.target, rel))

    WHITE, GREY, BLACK = 0, 1, 2
    colour: dict[str, int] = {}
    reported: set[frozenset[str]] = set()

    def walk(node: str, trail: list[str]) -> None:
        colour[node] = GREY
        for neighbour, rel in spec_graph.get(node, []):
            state = colour.get(neighbour, WHITE)
            if state == GREY:
                cycle = trail[trail.index(neighbour) :] + [neighbour] if neighbour in trail else [node, neighbour]
                sig = frozenset(cycle)
                if sig not in reported:
                    reported.add(sig)
                    findings.append(
                        Finding(
                            "REL005",
                            SEVERITY_ERROR,
                            "Specialization closes a cycle: "
                            + " -> ".join(cycle)
                            + " -- specialization must form a strict hierarchy",
                            file=_rel(model.root, rel.source_path),
                            locator=rel.locator,
                            concept=rel.id,
                        )
                    )
            elif state == WHITE:
                walk(neighbour, trail + [neighbour])
        colour[node] = BLACK

    for node in sorted(spec_graph):
        if colour.get(node, WHITE) == WHITE:
            walk(node, [node])
    return findings


def check_relationship_attributes(model: dsl.Model) -> list[Finding]:
    """REL006: relationship-type-specific attributes must match their ArchiMate relationship type."""
    findings: list[Finding] = []
    for rel in sorted(model.relationships.values(), key=lambda r: r.id):
        rel_file = _rel(model.root, rel.source_path)
        if rel.access_type and rel.type != "Access":
            findings.append(
                Finding(
                    "REL006",
                    SEVERITY_WARNING,
                    f"accessType '{rel.access_type}' is only valid on Access relationships, not {rel.type}",
                    file=rel_file,
                    locator=rel.locator,
                    concept=rel.id,
                )
            )
        if rel.modifier and rel.type != "Influence":
            findings.append(
                Finding(
                    "REL006",
                    SEVERITY_WARNING,
                    f"modifier '{rel.modifier}' is only valid on Influence relationships, not {rel.type}",
                    file=rel_file,
                    locator=rel.locator,
                    concept=rel.id,
                )
            )
        if rel.is_directed is not None and rel.type != "Association":
            findings.append(
                Finding(
                    "REL006",
                    SEVERITY_WARNING,
                    f"isDirected is only valid on Association relationships, not {rel.type}",
                    file=rel_file,
                    locator=rel.locator,
                    concept=rel.id,
                )
            )
    return findings


def check_naming(model: dsl.Model) -> list[Finding]:
    findings: list[Finding] = []
    by_type_name: dict[tuple[str, str], str] = {}
    for element in sorted(model.elements.values(), key=lambda e: e.id):
        rel_file = _rel(model.root, element.source_path)
        name = element.name
        if _PLACEHOLDER_RE.search(name):
            findings.append(
                Finding(
                    "NAME001",
                    SEVERITY_WARNING,
                    f"name contains a placeholder: {name!r}",
                    file=rel_file,
                    locator=element.locator,
                    concept=element.id,
                )
            )
        if name != name.strip() or "  " in name:
            findings.append(
                Finding(
                    "NAME002",
                    SEVERITY_WARNING,
                    f"name has irregular whitespace: {name!r}",
                    file=rel_file,
                    locator=element.locator,
                    concept=element.id,
                )
            )
        if len(name) < 3:
            findings.append(
                Finding(
                    "NAME003",
                    SEVERITY_WARNING,
                    f"name is too short to be meaningful: {name!r}",
                    file=rel_file,
                    locator=element.locator,
                    concept=element.id,
                )
            )
        key = (element.type, name.casefold())
        if key in by_type_name:
            findings.append(
                Finding(
                    "NAME004",
                    SEVERITY_WARNING,
                    f"another {element.type} named {name!r} already exists ('{by_type_name[key]}') -- "
                    "duplicate names across a model are an EA smell and break traceability",
                    file=rel_file,
                    locator=element.locator,
                    concept=element.id,
                )
            )
        else:
            by_type_name[key] = element.id
    return findings


def check_motivation(model: dsl.Model) -> list[Finding]:
    """The AD-09 applicability selector: what a motivation element binds must be real."""
    findings: list[Finding] = []
    for element in sorted(model.elements.values(), key=lambda e: e.id):
        if not element.applies_to:
            continue
        rel_file = _rel(model.root, element.source_path)
        if oracle.layer_of(element.type) != "Motivation":
            findings.append(
                Finding(
                    "MOT002",
                    SEVERITY_ERROR,
                    f"appliesTo is an applicability selector for Motivation-layer elements; "
                    f"{element.type} is not one -- model this dependency as a relationship instead",
                    file=rel_file,
                    locator=element.locator,
                    concept=element.id,
                )
            )
        for ref in element.applies_to:
            if ref not in model.elements:
                findings.append(
                    Finding(
                        "MOT001",
                        SEVERITY_ERROR,
                        f"appliesTo references '{ref}' which does not resolve to an element",
                        file=rel_file,
                        locator=element.locator,
                        concept=element.id,
                    )
                )
    return findings


def check_standards(model: dsl.Model, today: date | None = None) -> list[Finding]:
    """SIB lifecycle enforcement: what an element claims to follow must exist, and
    following a dead standard needs either a migration or a time-bounded waiver."""
    from . import govern  # local import: govern.py imports Finding from here

    findings: list[Finding] = []
    if not any(e.standards for e in model.elements.values()):
        return findings
    today = today or date.today()
    governance = govern.load(model.root)

    for element in sorted(model.elements.values(), key=lambda e: e.id):
        rel_file = _rel(model.root, element.source_path)
        for ref in element.standards:
            standard = governance.standards.get(ref)
            if standard is None:
                findings.append(
                    Finding(
                        "STD001",
                        SEVERITY_ERROR,
                        f"references standard '{ref}' which is not in the SIB (standards/)",
                        file=rel_file,
                        locator=element.locator,
                        concept=element.id,
                    )
                )
                continue
            if standard.lifecycle not in {"deprecated", "retired"}:
                continue
            successor = f" -- successor: {standard.successor}" if standard.successor else ""
            dispensation = governance.covering(element.id, ref, today)
            if dispensation is not None:
                findings.append(
                    Finding(
                        "STD004",
                        SEVERITY_INFO,
                        f"{standard.lifecycle} standard '{ref}' is covered by dispensation "
                        f"'{dispensation.id}' until {dispensation.expires}{successor}",
                        file=rel_file,
                        locator=element.locator,
                        concept=element.id,
                    )
                )
            elif standard.lifecycle == "retired":
                findings.append(
                    Finding(
                        "STD002",
                        SEVERITY_ERROR,
                        f"references retired standard '{ref}'{successor} -- migrate, or file a "
                        "time-bounded dispensation (governance-log/dispensations/)",
                        file=rel_file,
                        locator=element.locator,
                        concept=element.id,
                    )
                )
            else:
                findings.append(
                    Finding(
                        "STD003",
                        SEVERITY_WARNING,
                        f"references deprecated standard '{ref}'{successor} -- plan the migration "
                        "before it is retired",
                        file=rel_file,
                        locator=element.locator,
                        concept=element.id,
                    )
                )
    return findings


def check_iso_alignment(model: dsl.Model) -> list[Finding]:
    """ISO/IEC/IEEE 42010 6.3-6.4: stakeholders hold concerns, views frame them.

    These are the checkable halves of the standard's conformance list. Reference
    errors are always on; the coverage warnings fire only once the repository has
    started declaring concerns -- a model that does not use the apparatus yet is
    not nagged about it.
    """
    findings: list[Finding] = []
    uses_apparatus = bool(model.concerns) or bool(model.stakeholders)

    for stakeholder in sorted(model.stakeholders.values(), key=lambda s: s.id):
        rel_file = _rel(model.root, stakeholder.source_path)
        for ref in stakeholder.concerns:
            if ref not in model.concerns:
                findings.append(
                    Finding(
                        "ISO002",
                        SEVERITY_ERROR,
                        f"stakeholder holds unknown concern '{ref}'",
                        file=rel_file,
                        locator=stakeholder.locator,
                        concept=stakeholder.id,
                    )
                )
        if not stakeholder.concerns:
            findings.append(
                Finding(
                    "ISO004",
                    SEVERITY_WARNING,
                    f"stakeholder '{stakeholder.name}' holds no concerns -- either capture what "
                    "they care about or leave them out of the architecture description",
                    file=rel_file,
                    locator=stakeholder.locator,
                    concept=stakeholder.id,
                )
            )

    framed: set[str] = set()
    for view in sorted(model.views.values(), key=lambda v: v.id):
        rel_file = _rel(model.root, view.source_path)
        for ref in view.concerns:
            if ref not in model.concerns:
                findings.append(
                    Finding(
                        "ISO001",
                        SEVERITY_ERROR,
                        f"view frames unknown concern '{ref}'",
                        file=rel_file,
                        locator=view.locator,
                        concept=view.id,
                    )
                )
            else:
                framed.add(ref)
        if uses_apparatus and not view.concerns:
            findings.append(
                Finding(
                    "ISO005",
                    SEVERITY_WARNING,
                    f"view '{view.name}' frames no declared concern -- a view that answers "
                    "no stakeholder question is a view nobody reads",
                    file=rel_file,
                    locator=view.locator,
                    concept=view.id,
                )
            )

    held = {ref for s in model.stakeholders.values() for ref in s.concerns}
    for concern in sorted(model.concerns.values(), key=lambda c: c.id):
        rel_file = _rel(model.root, concern.source_path)
        if concern.id not in framed:
            findings.append(
                Finding(
                    "ISO003",
                    SEVERITY_WARNING,
                    f"concern is framed by no view: {concern.statement!r} -- an unaddressed "
                    "concern is a documented gap in the architecture description",
                    file=rel_file,
                    locator=concern.locator,
                    concept=concern.id,
                )
            )
        if concern.id not in held:
            findings.append(
                Finding(
                    "ISO006",
                    SEVERITY_WARNING,
                    f"no stakeholder holds concern {concern.statement!r} -- concerns belong "
                    "to someone; an ownerless concern cannot be prioritised or confirmed",
                    file=rel_file,
                    locator=concern.locator,
                    concept=concern.id,
                )
            )
    return findings


VIEW_SIZE_LIMIT = 30


def check_views(model: dsl.Model) -> list[Finding]:
    """VIEW001-VIEW002: layout hints that name nothing, and views nobody can read (D12)."""
    findings: list[Finding] = []
    for view in sorted(model.views.values(), key=lambda v: v.id):
        rel_file = _rel(model.root, view.source_path)
        included = set(view.include)
        order = view.layout.get("order") if isinstance(view.layout, dict) else None
        order_items = [str(e) for e in order if isinstance(e, (str, int)) and not isinstance(e, bool)] if isinstance(order, list) else []
        stray = [e for e in order_items if e not in included]
        if stray:
            findings.append(
                Finding(
                    "VIEW001",
                    SEVERITY_WARNING,
                    f"layout order names {', '.join(sorted(set(stray)))}, which the view does not include -- a "
                    "hint about nothing on the page; include them or drop them from the order",
                    file=rel_file,
                    locator=view.locator,
                    concept=view.id,
                )
            )
        shown = list(dict.fromkeys(e for e in view.include if e in model.elements))
        if len(shown) > VIEW_SIZE_LIMIT:
            by_layer: dict[str, int] = {}
            for element_id in shown:
                layer = oracle.layer_of(model.elements[element_id].type)
                by_layer[layer] = by_layer.get(layer, 0) + 1
            split = ", ".join(f"{layer} {by_layer[layer]}" for layer in oracle.LAYER_ORDER if layer in by_layer)
            findings.append(
                Finding(
                    "VIEW002",
                    SEVERITY_INFO,
                    f"{len(shown)} elements -- past the {VIEW_SIZE_LIMIT} a reader takes in at once. Split it, "
                    f"for instance by layer ({split}), or by the concern each part answers",
                    file=rel_file,
                    locator=view.locator,
                    concept=view.id,
                )
            )
    return findings


def check_smells(model: dsl.Model) -> list[Finding]:
    """Starter subset of the EA smells catalogue, as deterministic graph queries."""
    findings: list[Finding] = []
    connected: set[str] = set()
    for relationship in model.relationships.values():
        connected.add(relationship.source)
        connected.add(relationship.target)
    # appliesTo bindings are connectivity too: a requirement that binds a system is
    # not an isolated element, and neither is the system it binds.
    for element in model.elements.values():
        for ref in element.applies_to:
            if ref in model.elements:
                connected.add(element.id)
                connected.add(ref)
    for element in sorted(model.elements.values(), key=lambda e: e.id):
        if element.id in connected:
            continue
        findings.append(
            Finding(
                "SMELL001",
                SEVERITY_WARNING,
                f"{element.type} '{element.name}' has no relationships (isolated element / dead component)",
                file=_rel(model.root, element.source_path),
                locator=element.locator,
                concept=element.id,
            )
        )
    return findings


def _plateaus(model: dsl.Model) -> list[dsl.Element]:
    return sorted((e for e in model.elements.values() if e.type == "Plateau"), key=lambda e: e.id)


def check_roadmap(model: dsl.Model, today: date | None = None) -> list[Finding]:
    """The Implementation & Migration layer, held to what a roadmap has to be.

    ArchiMate already has the concepts -- ``Plateau``, ``Gap``, ``WorkPackage``,
    ``Deliverable`` -- so nothing new is invented here; they validated the day the
    schema was generated from the oracle. What the standard does not carry is a *date*
    on a plateau, without which a sequence of states is a set of states. That is one
    interpreted property key, so the schema constrains it (the ``timeDisposition``
    lesson) and these rules make it mean something.

    A plateau's membership is the ArchiMate idiom: the plateau aggregates or composes
    the elements that exist in that state. A gap is associated with the plateau it sits
    before -- association is the only relationship the matrix permits there.
    """
    today = today or date.today()
    findings: list[Finding] = []
    plateaus = _plateaus(model)

    by_date: dict[str, list[str]] = {}
    parsed: dict[str, date] = {}
    for plateau in plateaus:
        rel_file = _rel(model.root, plateau.source_path)
        raw = plateau.properties.get("plateauDate", "")
        if not raw:
            findings.append(
                Finding(
                    "PLAT001",
                    SEVERITY_ERROR,
                    "Plateau has no 'plateauDate' property -- a plateau without a date is a "
                    "state, not a step: nothing can order it, and the roadmap cannot say what "
                    "comes first",
                    file=rel_file,
                    locator=plateau.locator,
                    concept=plateau.id,
                )
            )
            continue
        try:
            parsed[plateau.id] = datetime.strptime(raw, "%Y-%m-%d").date()
        except ValueError:
            # Same trap as DISP008/REQ009: shape-valid, calendar-impossible, and it
            # would silently drop the plateau out of every ordering that reads it.
            findings.append(
                Finding(
                    "PLAT003",
                    SEVERITY_ERROR,
                    f"plateauDate {raw!r} is not a real calendar date -- the roadmap is ordered "
                    "by it, so an unreadable date removes this plateau from the sequence",
                    file=rel_file,
                    locator=plateau.locator,
                    concept=plateau.id,
                )
            )
            continue
        by_date.setdefault(raw, []).append(plateau.id)

    for raw, ids in sorted(by_date.items()):
        if len(ids) > 1:
            for plateau_id in sorted(ids[1:]):
                findings.append(
                    Finding(
                        "PLAT002",
                        SEVERITY_ERROR,
                        f"shares plateauDate {raw} with {', '.join(sorted(set(ids) - {plateau_id}))} -- "
                        "two states of the architecture at the same instant is not a sequence",
                        file=_rel(model.root, model.elements[plateau_id].source_path),
                        locator=model.elements[plateau_id].locator,
                        concept=plateau_id,
                    )
                )

    # Gap -> Plateau is Association in the 3.2 matrix, and association is exactly the
    # relationship `impact` refuses to traverse -- so this rule is what makes the link
    # load-bearing anywhere.
    plateau_ids = {p.id for p in plateaus}
    associated_gaps: set[str] = set()
    for relationship in model.relationships.values():
        for near, far in ((relationship.source, relationship.target), (relationship.target, relationship.source)):
            if near in model.elements and model.elements[near].type == "Gap" and far in plateau_ids:
                associated_gaps.add(near)
    for element in sorted(model.elements.values(), key=lambda e: e.id):
        if element.type == "Gap" and element.id not in associated_gaps:
            findings.append(
                Finding(
                    "PLAT004",
                    SEVERITY_WARNING,
                    "Gap is associated with no Plateau -- a gap describes the distance between "
                    "two states, so one that names neither cannot be planned or closed",
                    file=_rel(model.root, element.source_path),
                    locator=element.locator,
                    concept=element.id,
                )
            )

    in_a_plateau: set[str] = set()
    for relationship in model.relationships.values():
        if relationship.source in plateau_ids and relationship.type in {"Aggregation", "Composition"}:
            in_a_plateau.add(relationship.target)

    # The flagship: an intent with no plan. Only when a roadmap exists at all -- a
    # repository that has not started planning is not failing this rule, it simply has
    # no roadmap, and `kpi`/`debt` are where that shows.
    if plateau_ids:
        for element in sorted(model.elements.values(), key=lambda e: e.id):
            disposition = element.properties.get("timeDisposition")
            if disposition in {"Migrate", "Eliminate"} and element.id not in in_a_plateau:
                findings.append(
                    Finding(
                        "PLAT005",
                        SEVERITY_WARNING,
                        f"TIME disposition is '{disposition}' but no Plateau includes it -- the "
                        "portfolio decision has been taken and no plan carries it; either add it "
                        "to a plateau or stop claiming the disposition",
                        file=_rel(model.root, element.source_path),
                        locator=element.locator,
                        concept=element.id,
                    )
                )

    if parsed and all(reached < today for reached in parsed.values()):
        latest = max(parsed.items(), key=lambda item: (item[1], item[0]))
        findings.append(
            Finding(
                "PLAT006",
                SEVERITY_WARNING,
                f"every Plateau is in the past (the last, '{latest[0]}', on {latest[1].isoformat()}) -- "
                "a roadmap whose horizon has passed is a record of intentions, not a plan; "
                "close it or extend it",
                file=_rel(model.root, model.elements[latest[0]].source_path),
                locator=model.elements[latest[0]].locator,
                concept=latest[0],
            )
        )

    delivered: set[str] = set()
    for relationship in model.relationships.values():
        source = model.elements.get(relationship.source)
        target = model.elements.get(relationship.target)
        if (
            source is not None
            and target is not None
            and source.type == "WorkPackage"
            and target.type == "Deliverable"
            and relationship.type == "Realization"
        ):
            delivered.add(source.id)
    for element in sorted(model.elements.values(), key=lambda e: e.id):
        if element.type == "WorkPackage" and element.id not in delivered:
            findings.append(
                Finding(
                    "PLAT007",
                    SEVERITY_WARNING,
                    "WorkPackage realizes no Deliverable -- a work package with no output is a "
                    "project nobody can accept or refuse",
                    file=_rel(model.root, element.source_path),
                    locator=element.locator,
                    concept=element.id,
                )
            )
    return findings


def check_security(model: dsl.Model) -> list[Finding]:
    """SEC001-SEC003: the security vocabulary, read where a repository uses it.

    Every rule here is silent until the model declares the property it reads -- a
    repository that records no exposure, no trust zone and no personal data is not
    breaking its security architecture, it has not started one. "Governed" has one
    definition (`security.governed_ids`): an obligation binds the element, or it claims a
    standard. Nothing reads an obligation's text to decide whether it is "about security".
    """
    from . import security  # local: security imports nothing from here, but keep it lazy

    findings: list[Finding] = []
    governed = security.governed_ids(model)
    for element in sorted(model.elements.values(), key=lambda e: e.id):
        rel_file = _rel(model.root, element.source_path)
        if element.properties.get("exposure") == "public" and element.id not in governed:
            level, holders = security.effective_classification(model, element)
            if level in security.SENSITIVE:
                where = "itself" if holders == [element.id] else ", ".join(h for h in holders)
                findings.append(
                    Finding(
                        "SEC001",
                        SEVERITY_WARNING,
                        f"publicly exposed and holding {level} data ({where}), with no requirement, "
                        "constraint or principle binding it and no standard claimed -- record the "
                        "control that protects it, or the decision that it needs none",
                        file=rel_file,
                        locator=element.locator,
                        concept=element.id,
                    )
                )
        personal = element.properties.get("personalData", "")
        scopes = genschema.split_regulatory_scopes(element.properties.get("regulatoryScope"))
        if personal in ("personal", "special-category") and "gdpr" not in scopes:
            findings.append(
                Finding(
                    "SEC003",
                    SEVERITY_WARNING,
                    f"holds {personal} data but is outside the GDPR scope (regulatoryScope does not "
                    "include 'gdpr') -- the record of processing activities will not list it, and "
                    "a register that silently omits a system is the failure mode that matters",
                    file=rel_file,
                    locator=element.locator,
                    concept=element.id,
                )
            )
    for relationship in security.crossings(model):
        if relationship.source in governed or relationship.target in governed:
            continue
        source, target = model.elements[relationship.source], model.elements[relationship.target]
        findings.append(
            Finding(
                "SEC002",
                SEVERITY_WARNING,
                f"{relationship.type} from '{source.name}' (zone {source.properties.get('trustZone')}) "
                f"to '{target.name}' (zone {target.properties.get('trustZone')}) crosses a trust "
                "boundary, and nothing governs either end -- bind the control as a requirement, "
                "or start from a threat assessment (propose --from threats)",
                file=_rel(model.root, relationship.source_path),
                locator=relationship.locator,
                concept=relationship.id,
            )
        )
    return findings


# --------------------------------------------------------------------------- entry point

CHECK_ORDER = (
    "oracle",
    "schema",
    "config",
    "identifiers",
    "references",
    "provenance",
    "governance",
    "matrix",
    "cycles",
    "junctions",
    "specialization",
    "relationship-attributes",
    "duplicates",
    "motivation",
    "standards",
    "iso",
    "naming",
    "smells",
    "roadmap",
    "security",
)


def _run_checks(
    model: dsl.Model, documents: list[dsl.Document], root: Path, zone: str, today: date | None
) -> Report:
    schema = genschema.load_schema()

    findings: list[Finding] = []
    findings += check_oracle()
    findings += check_schema(root, documents, schema)
    findings += check_config(model)
    findings += check_identifiers(model)
    findings += check_references(model)
    findings += check_provenance(model)
    findings += check_governance_metadata(model, today=today)
    findings += check_relationship_matrix(model)
    findings += check_structural_cycles(model)
    findings += check_junctions(model)
    findings += check_specialization_and_self_loops(model)
    findings += check_relationship_attributes(model)
    findings += check_duplicate_relationships(model)
    findings += check_motivation(model)
    findings += check_standards(model, today=today)
    findings += check_iso_alignment(model)
    findings += check_views(model)
    findings += check_naming(model)
    findings += check_smells(model)
    findings += check_roadmap(model, today=today)
    findings += check_security(model)
    if zone == "approved":
        # The seal is about the files the approved zone holds, so it belongs to this zone's
        # gate alone: the promotion gate judges a merge that is not on disk yet, and a
        # staging overlay is not signed content.
        from . import seal  # local: seal imports Finding from here

        findings += seal.check_seal(root)

    severity_rank = {SEVERITY_ERROR: 0, SEVERITY_WARNING: 1, SEVERITY_INFO: 2}
    findings.sort(key=lambda f: (severity_rank.get(f.severity, 3), f.code, f.file, f.concept))

    report = Report(root=root, zone=zone, findings=findings)
    report.counts = {
        "elements": len(model.elements),
        "relationships": len(model.relationships),
        "views": len(model.views),
        "stakeholders": len(model.stakeholders),
        "concerns": len(model.concerns),
        "files": len(documents),
    }
    return report


def validate(root: Path, zone: str = "approved", today: date | None = None) -> Report:
    """Validate a zone. ``staging`` is validated as an overlay on ``approved``:
    staging is a proposed delta, so its relationships may reference approved
    elements and a same-id concept is an update proposal, not a duplicate."""
    model, documents, _config = dsl.load_zone(root, zone)
    return _run_checks(model, documents, root, zone, today)


def validate_promotion(
    root: Path, staging_paths: list[Path] | None = None, today: date | None = None
) -> Report:
    """The promotion gate: approved plus (selected) staging, judged by *approved*
    standards -- governance metadata is mandatory, and cross-file id collisions with
    non-shadowed approved files fail with ID001, matching exactly what the move produces.
    This is what must pass before any file leaves staging."""
    model, documents, _config = dsl.load_merged(
        root, staging_paths, zone_label="approved", strict_files=True
    )
    return _run_checks(model, documents, root, "approved+staging", today)
