"""The YAML authoring DSL: loading, configuration and the in-memory model.

Design notes (see docs/BLUEPRINT.md, AD-01/AD-03/AD-04):

* The DSL is the single source of truth and lives in fragmented YAML so git diffs
  stay reviewable. Interchange formats (Open Exchange XML) are build artifacts.
* Identifiers are author-supplied stable slugs, never generated -- re-running the
  pipeline must produce reviewable diffs, not rewrites.
* Every concept carries provenance (source file + verbatim quote) or is explicitly
  marked ``assumed`` with a rationale. Nothing is invented silently.
"""

from __future__ import annotations

import datetime as _datetime
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ZONES = ("approved", "staging")
CONFIG_FILENAME = "ea.config.yaml"

# What "this file does not parse" can raise. PyYAML resolves unquoted ISO dates to
# ``datetime.date`` *while parsing*, so an impossible one (``lastReviewed: 2026-06-31``
# -- a one-character typo) raises a bare ValueError from the constructor rather than a
# YAMLError. Catching only YAMLError turned that typo into a traceback out of every
# command instead of a SCHEMA000/FACT000 finding.
YAML_ERRORS = (yaml.YAMLError, ValueError, TypeError)

# libyaml's loader when the installed PyYAML was built with it, the pure-Python one
# otherwise. Same constructor and resolver either way -- so the same documents, and the
# same ``ValueError`` on an impossible unquoted date -- at a fraction of the parse time
# (10.8 of 69.7 seconds of a 3000-element ``validate`` was the pure-Python parser).
# tests/test_scale.py holds the two to identical documents on every committed fixture.
def _make_unique_loader(base: type) -> type:
    """Reject duplicate mapping keys instead of silently keeping the last one."""

    class _UniqueLoader(base):  # type: ignore[valid-type, misc]
        pass

    def _construct_mapping(loader: Any, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        mapping: dict[Any, Any] = {}
        for key_node, value_node in node.value:
            key = loader.construct_object(key_node, deep=deep)
            try:
                already = key in mapping
            except TypeError:
                already = False
            if already:
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"found duplicate key {key!r}",
                    key_node.start_mark,
                )
            mapping[key] = loader.construct_object(value_node, deep=deep)
        return mapping

    _UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping)
    return _UniqueLoader


_PY_UNIQUE_LOADER = _make_unique_loader(yaml.SafeLoader)
_YAML_LOADER = _make_unique_loader(yaml.CSafeLoader) if hasattr(yaml, "CSafeLoader") else _PY_UNIQUE_LOADER


def load_yaml(text: str) -> Any:
    """Parse repository YAML: safe types only, never code, no duplicate mapping keys.

    Raises one of ``YAML_ERRORS``. A file that fails to parse is parsed again by the
    pure-Python loader, which raises the error that reaches the report. The two word
    their errors differently -- libyaml drops the snippet and caret that show *where* --
    and a gate's output must not depend on how PyYAML was built on the machine that ran
    it. Errors are rare; the second parse is free.
    """
    try:
        return yaml.load(text, Loader=_YAML_LOADER)  # noqa: S506 -- a SafeLoader, C or Python
    except YAML_ERRORS:
        if _YAML_LOADER is _PY_UNIQUE_LOADER:
            raise
        return yaml.load(text, Loader=_PY_UNIQUE_LOADER)  # noqa: S506 -- the reference loader

DEFAULT_CONFIG: dict[str, Any] = {
    "name": "Enterprise Architecture Model",
    "documentation": "",
    # Elements not reviewed within this many days raise a staleness warning.
    "stalenessDays": 365,
    # Minimum similarity for a provenance quote to count as an approximate match.
    "quoteMatchThreshold": 0.90,
    # Directory (relative to root) that provenance file references resolve against.
    "factsRoot": ".",
    # Directory (relative to root) holding the raw source documents ea-intake reads.
    "sourcesDir": "facts/sources",
}


@dataclass(frozen=True)
class Provenance:
    """Either a direct citation (``file`` + ``quote``) or a reference to a fact in
    the register (``fact``), whose own quotes are already mechanically verified."""

    file: str = ""
    quote: str = ""
    fact: str = ""


@dataclass
class Concept:
    """Common fields of elements and relationships."""

    id: str
    type: str
    name: str
    documentation: str = ""
    owner: str = ""
    last_reviewed: str = ""
    provenance: list[Provenance] = field(default_factory=list)
    assumed: bool = False
    rationale: str = ""
    properties: dict[str, str] = field(default_factory=dict)
    source_path: Path | None = None
    locator: str = ""


@dataclass
class Element(Concept):
    # Motivation-layer applicability selector (AD-09): which elements this
    # requirement/constraint/principle/goal binds. Validated by MOT001/MOT002.
    applies_to: list[str] = field(default_factory=list)
    # SIB references: standards this element claims to follow. Validated by STD001-004
    # against standards/ lifecycle states and open dispensations.
    standards: list[str] = field(default_factory=list)
    # Optional per-element property overrides on a Plateau (Phase 10B):
    # element_id -> {property_name: value_in_this_plateau}.
    plateau_overrides: dict[str, dict[str, str]] = field(default_factory=dict)


@dataclass
class Relationship(Concept):
    source: str = ""
    target: str = ""
    # ArchiMate 3.2 relationship attributes (Open Exchange XSD §RelationshipType):
    access_type: str = ""  # on Access: Access | Read | Write | ReadWrite
    modifier: str = ""  # on Influence: +, ++, -, --, ...
    is_directed: bool | None = None  # on Association: true | false


@dataclass
class View:
    id: str
    name: str
    viewpoint: str = ""
    documentation: str = ""
    include: list[str] = field(default_factory=list)
    # ISO 42010: the concerns this view frames. Checked by the ISO* rules.
    concerns: list[str] = field(default_factory=list)
    # Layout hints (D12): groupBy, columns, order -- content-shaped, never coordinates.
    layout: dict[str, Any] = field(default_factory=dict)
    source_path: Path | None = None
    locator: str = ""


@dataclass
class Stakeholder:
    """ISO 42010 §6.3: someone with an interest in the architecture. Part of the
    architecture-description apparatus, not an ArchiMate model element."""

    id: str
    name: str
    description: str = ""
    concerns: list[str] = field(default_factory=list)
    source_path: Path | None = None
    locator: str = ""


@dataclass
class Concern:
    """ISO 42010 §6.4: an interest in the system relevant to a stakeholder."""

    id: str
    statement: str
    source_path: Path | None = None
    locator: str = ""


@dataclass
class Document:
    path: Path
    data: dict[str, Any] | None
    parse_error: str = ""


@dataclass
class Model:
    root: Path
    zone: str
    config: dict[str, Any]
    elements: dict[str, Element] = field(default_factory=dict)
    relationships: dict[str, Relationship] = field(default_factory=dict)
    views: dict[str, View] = field(default_factory=dict)
    stakeholders: dict[str, Stakeholder] = field(default_factory=dict)
    concerns: dict[str, Concern] = field(default_factory=dict)
    duplicate_ids: list[tuple[str, Path, Path]] = field(default_factory=list)

    @property
    def name(self) -> str:
        return str(self.config.get("name", DEFAULT_CONFIG["name"]))

    @property
    def documentation(self) -> str:
        return str(self.config.get("documentation", ""))

    def facts_root(self) -> Path:
        return (self.root / str(self.config.get("factsRoot", "."))).resolve()


def load_config_checked(root: Path) -> tuple[dict[str, Any], str]:
    """Load ``ea.config.yaml`` merged with defaults, plus any read/parse/shape error."""
    config = dict(DEFAULT_CONFIG)
    path = root / CONFIG_FILENAME
    if not path.exists():
        return config, ""
    if not path.is_file():
        return config, f"{CONFIG_FILENAME} exists but is not a regular file"
    try:
        loaded = load_yaml(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, *YAML_ERRORS) as exc:
        return config, f"cannot read {CONFIG_FILENAME}: {exc}"
    if loaded is None:
        return config, ""
    if not isinstance(loaded, dict):
        return config, f"top level of {CONFIG_FILENAME} must be a mapping"
    config.update(loaded)
    return config, ""


def load_config(root: Path) -> dict[str, Any]:
    config, _error = load_config_checked(root)
    return config


def config_number(
    config: dict[str, Any],
    key: str,
    default: int | float,
    minimum: int | float | None = None,
    maximum: int | float | None = None,
) -> tuple[Any, str]:
    """Coerce a configured number, never raising. Returns ``(value, problem)``.

    ``ea.config.yaml`` is repository content, and two of its keys decide how strict
    other rules are. A typo there must therefore produce a *finding* (SCHEMA002, with
    the default applied) rather than a traceback that takes the whole gate down --
    and a threshold outside its usable range must be caught, because
    ``quoteMatchThreshold: 90`` would silently turn every verified quote into an error.
    """
    raw = config.get(key, default)
    if isinstance(raw, bool):  # bool is an int subclass; a flag here is a mistake
        return default, f"{key}: expected a number, got the boolean {raw!r}"
    if isinstance(raw, float) and not math.isfinite(raw):
        return default, f"{key}: expected a finite number, got {raw!r}"
    try:
        value = type(default)(raw)
    except (TypeError, ValueError, OverflowError):
        return default, f"{key}: expected a number, got {raw!r}"
    if isinstance(value, float) and not math.isfinite(value):
        return default, f"{key}: expected a finite number, got {raw!r}"
    if minimum is not None and value < minimum:
        return default, f"{key}: {value} is below the usable minimum {minimum}"
    if maximum is not None and value > maximum:
        return default, f"{key}: {value} is above the usable maximum {maximum}"
    return value, ""


def resolve_provenance_file(root: Path, facts_root: Path, reference: str) -> tuple[Path | None, str]:
    """Resolve a provenance ``file:`` reference, refusing to leave the repository.

    Returns ``(path, problem)``. Traceability must point at content a reviewer can
    open in this repository: a reference that escapes it (``../../secrets.txt``) is
    either a mistake or a way to have the validator confirm a quote against a file
    nobody reviews -- which, in CI on untrusted content, also probes the runner's
    filesystem. Reported as PROV008 / FACT008 instead of being read.
    """
    if "\x00" in reference:
        return None, "contains an embedded null byte"
    try:
        candidate = (facts_root / reference).resolve()
    except (OSError, ValueError) as exc:
        return None, f"cannot resolve provenance path: {exc}"
    if not candidate.is_relative_to(root.resolve()):
        return None, f"resolves outside the repository: {candidate}"
    return candidate, ""


def zone_dir(root: Path, zone: str) -> Path:
    return root / "model" / zone


def _normalize_scalars(value: Any) -> Any:
    """Render YAML's implicit date/datetime types back as ISO strings.

    ``lastReviewed: 2026-07-15`` is parsed by YAML as a ``datetime.date``, which would
    otherwise fail schema validation and force authors to quote every date. Normalizing
    here keeps both spellings valid.
    """
    if isinstance(value, dict):
        return {k: _normalize_scalars(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalize_scalars(v) for v in value]
    if isinstance(value, _datetime.datetime):
        return value.date().isoformat()
    if isinstance(value, _datetime.date):
        return value.isoformat()
    return value


def load_documents(root: Path, zone: str) -> list[Document]:
    """Read every YAML file in the zone, path-sorted for deterministic output."""
    directory = zone_dir(root, zone)
    documents: list[Document] = []
    if not directory.is_dir():
        return documents
    # is_file() matters: a *directory* named like a YAML file would otherwise be opened
    # and crash the loader instead of being ignored.
    paths = sorted(p for p in directory.rglob("*") if p.is_file() and p.suffix in {".yaml", ".yml"})
    for path in paths:
        try:
            data = load_yaml(path.read_text(encoding="utf-8"))
        except YAML_ERRORS as exc:
            documents.append(Document(path=path, data=None, parse_error=str(exc)))
            continue
        if data is None:
            data = {}
        if not isinstance(data, dict):
            documents.append(
                Document(path=path, data=None, parse_error="top level of a model file must be a mapping")
            )
            continue
        documents.append(Document(path=path, data=_normalize_scalars(data)))
    return documents


def _provenance(raw: Any) -> list[Provenance]:
    if raw is None:
        return []
    items = raw if isinstance(raw, list) else [raw]
    out: list[Provenance] = []
    for item in items:
        if isinstance(item, dict):
            out.append(
                Provenance(
                    file=str(item.get("file", "") or ""),
                    quote=str(item.get("quote", "") or ""),
                    fact=str(item.get("fact", "") or ""),
                )
            )
    return out


def _properties(raw: Any) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    return {str(k): "" if v is None else str(v) for k, v in raw.items()}


def _common_kwargs(item: dict[str, Any], path: Path, locator: str) -> dict[str, Any]:
    return {
        "id": str(item.get("id", "")),
        "type": str(item.get("type", "")),
        "name": str(item.get("name", "")),
        "documentation": str(item.get("documentation", "") or ""),
        "owner": str(item.get("owner", "") or ""),
        "last_reviewed": str(item.get("lastReviewed", "") or ""),
        "provenance": _provenance(item.get("provenance")),
        "assumed": bool(item.get("assumed", False)),
        "rationale": str(item.get("rationale", "") or ""),
        "properties": _properties(item.get("properties")),
        "source_path": path,
        "locator": locator,
    }


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _id_list(value: Any) -> list[str]:
    return [str(x) for x in _as_list(value) if isinstance(x, (str, int)) and not isinstance(x, bool)]


def build_model(root: Path, zone: str, documents: list[Document], config: dict[str, Any]) -> Model:
    """Assemble a Model best-effort; malformed items are skipped (validator reports them)."""
    model = Model(root=root, zone=zone, config=config)
    for doc in documents:
        if doc.data is None:
            continue
        for index, item in enumerate(_as_list(doc.data.get("elements"))):
            if not isinstance(item, dict) or not item.get("id"):
                continue
            locator = f"elements[{index}]"
            raw_overrides = item.get("plateauOverrides")
            overrides: dict[str, dict[str, str]] = {}
            if isinstance(raw_overrides, dict):
                for target_id, props in raw_overrides.items():
                    if isinstance(props, dict):
                        overrides[str(target_id)] = {str(k): str(v) for k, v in props.items() if v is not None}
            element = Element(
                **_common_kwargs(item, doc.path, locator),
                applies_to=_id_list(item.get("appliesTo")),
                standards=_id_list(item.get("standards")),
                plateau_overrides=overrides,
            )
            _register(model, model.elements, element.id, element, doc.path)
        for index, item in enumerate(_as_list(doc.data.get("relationships"))):
            if not isinstance(item, dict) or not item.get("id"):
                continue
            locator = f"relationships[{index}]"
            raw_directed = item.get("isDirected")
            relationship = Relationship(
                **_common_kwargs(item, doc.path, locator),
                source=str(item.get("source", "")),
                target=str(item.get("target", "")),
                access_type=str(item.get("accessType", "") or ""),
                modifier=str(item.get("modifier", "") or ""),
                is_directed=raw_directed if isinstance(raw_directed, bool) else None,
            )
            _register(model, model.relationships, relationship.id, relationship, doc.path)
        for index, item in enumerate(_as_list(doc.data.get("views"))):
            if not isinstance(item, dict) or not item.get("id"):
                continue
            view = View(
                id=str(item.get("id", "")),
                name=str(item.get("name", "") or ""),
                viewpoint=str(item.get("viewpoint", "") or ""),
                documentation=str(item.get("documentation", "") or ""),
                include=_id_list(item.get("include")),
                concerns=_id_list(item.get("concerns")),
                layout=dict(item["layout"]) if isinstance(item.get("layout"), dict) else {},
                source_path=doc.path,
                locator=f"views[{index}]",
            )
            _register(model, model.views, view.id, view, doc.path)
        for index, item in enumerate(_as_list(doc.data.get("stakeholders"))):
            if not isinstance(item, dict) or not item.get("id"):
                continue
            stakeholder = Stakeholder(
                id=str(item.get("id", "")),
                name=str(item.get("name", "") or ""),
                description=str(item.get("description", "") or ""),
                concerns=_id_list(item.get("concerns")),
                source_path=doc.path,
                locator=f"stakeholders[{index}]",
            )
            _register(model, model.stakeholders, stakeholder.id, stakeholder, doc.path)
        for index, item in enumerate(_as_list(doc.data.get("concerns"))):
            if not isinstance(item, dict) or not item.get("id"):
                continue
            concern = Concern(
                id=str(item.get("id", "")),
                statement=str(item.get("statement", "") or ""),
                source_path=doc.path,
                locator=f"concerns[{index}]",
            )
            _register(model, model.concerns, concern.id, concern, doc.path)
    return model


def _register(model: Model, bucket: dict[str, Any], key: str, value: Any, path: Path) -> None:
    existing = bucket.get(key)
    if existing is not None:
        first = existing.source_path or path
        model.duplicate_ids.append((key, first, path))
        return
    bucket[key] = value


def load(root: Path, zone: str) -> tuple[Model, list[Document], dict[str, Any]]:
    config = load_config(root)
    documents = load_documents(root, zone)
    model = build_model(root, zone, documents, config)
    return model, documents, config


def load_zone(root: Path, zone: str) -> tuple[Model, list[Document], dict[str, Any]]:
    """What a zone *means*, in one place: ``staging`` is an overlay on ``approved``.

    Every command that reads a zone goes through here, so they cannot disagree.
    They used to: ``validate --zone staging`` applied the overlay and passed, while
    ``compile --zone staging`` loaded staging alone and refused with "unresolved
    endpoint; validate before compiling" -- for a delta that had just validated.
    """
    if zone == "staging":
        return load_merged(root, zone_label="staging")
    return load(root, zone)


def shadowed_approved_files(root: Path, staging_paths: list[Path]) -> set[Path]:
    """Approved files that promoting these staging files would overwrite.

    Promotion is a rename onto the mirrored path, so an approved file whose
    zone-relative path matches a staging one is *replaced*, not merged with.
    """
    staging_dir = zone_dir(root, "staging").resolve()
    approved_dir = zone_dir(root, "approved").resolve()
    shadowed: set[Path] = set()
    for path in staging_paths:
        resolved = path.resolve()
        if not resolved.is_relative_to(staging_dir):
            continue
        target = approved_dir / resolved.relative_to(staging_dir)
        if target.is_file():
            shadowed.add(target)
    return shadowed


def load_merged(
    root: Path,
    staging_paths: list[Path] | None = None,
    zone_label: str = "staging",
    *,
    strict_files: bool = False,
) -> tuple[Model, list[Document], dict[str, Any]]:
    """Load ``staging`` overlaid on ``approved``: staging is a proposed *delta*.

    A staging concept with the same id as an approved one replaces it (an update
    proposal) while drafting; a staging relationship may reference approved elements.
    Duplicates *within* a zone are still errors. ``staging_paths`` restricts the overlay
    to selected staging files, which is what partial promotion simulates.

    **File shadowing.** Promotion moves ``model/staging/x.yaml`` onto
    ``model/approved/x.yaml``, replacing it whole. So a staging file with the same
    zone-relative path as an approved one shadows it here: the approved file is left
    out of the merge, because after the move its content no longer exists.

    With ``strict_files=True`` (used by the promotion gate), the surviving approved files
    and selected staging files are assembled as one flat zone -- matching exactly what
    ``model/approved/`` will hold after the move. Re-using an approved id in a *different*
    filename therefore surfaces as ``ID001`` before anything moves, rather than sealing a
    duplicate into the approved zone.
    """
    config = load_config(root)
    approved_docs = load_documents(root, "approved")
    staging_docs = load_documents(root, "staging")
    if staging_paths is not None:
        wanted = {p.resolve() for p in staging_paths}
        staging_docs = [d for d in staging_docs if d.path.resolve() in wanted]

    shadowed = shadowed_approved_files(root, [d.path for d in staging_docs])
    approved_docs = [d for d in approved_docs if d.path.resolve() not in shadowed]

    if strict_files:
        combined = approved_docs + staging_docs
        model = build_model(root, zone_label, combined, config)
        return model, combined, config

    model = build_model(root, zone_label, approved_docs, config)
    overlay = build_model(root, zone_label, staging_docs, config)
    model.duplicate_ids.extend(overlay.duplicate_ids)
    model.elements.update(overlay.elements)
    model.relationships.update(overlay.relationships)
    model.views.update(overlay.views)
    model.stakeholders.update(overlay.stakeholders)
    model.concerns.update(overlay.concerns)
    return model, approved_docs + staging_docs, config
