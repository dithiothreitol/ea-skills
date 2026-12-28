"""Solution architecture, APM/TCO, Integration Catalog (ICD), OpenAPI/AsyncAPI intake,
and SaaS/Shadow-IT delta discovery (Phase 10B).

Everything here is read-only derivation over the existing model and governance log
(except ``intake_api``, which writes a SHA-256-pinned citable source document into
``facts/sources/``):

* **TCO rollup** (`tco_summary`) — sums optional `annualRunCost` across applications,
  by TIME quadrant, by realized capability, across rationalization overlaps, and flags
  upcoming `contractRenewalDate` renewals. Returns ``None`` when no element carries
  `annualRunCost`, keeping repositories that do not price applications byte-identical.
* **Integration catalog / ICD** (`interfaces`) — derives every integration edge
  (`Flow`, `Serving`, `Triggering`, plus `Access` marked `integrationPattern: shared-db`),
  naming source/target owners, pattern (`sync-api|async-event|batch-file|shared-db`),
  trust-zone crossings, data objects, SLA/RTO and contract references.
* **ARB / HLD decision pack** (`arb_pack`) — one deterministic document for an
  Architecture Review Board review of a `WorkPackage` or element: scope, capabilities,
  Baseline->Target plateau diff, integration changes, change impact, security exposure,
  binding obligations (including ABB -> SBB inheritance), standards, standing ADRs,
  open dispensations and open assumptions.
* **OpenAPI / AsyncAPI intake** (`intake_api`) & `check --openapi` (`extract_api_tokens`).
* **SaaS / Shadow-IT discovery** (`saas_shadow_delta`) — compares an IdP/SSO or spend
  CSV export against approved applications and entity aliases.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from . import correspond, diff as diff_mod, dsl, facts as facts_mod, genschema, govern, i18n, impact, oracle, reports, security, tabular, ui
from .validate import _normalize


class SolutionError(RuntimeError):
    pass


# ------------------------------------------------------------------ ABB -> SBB inheritance


def inherited_abb_ancestors(model: dsl.Model, element_id: str) -> list[str]:
    """Walk Specialization / Realization upward to find ABB patterns an SBB implements."""
    seen: set[str] = {element_id}
    ancestors: list[str] = []
    frontier: list[str] = [element_id]
    while frontier:
        current = frontier.pop(0)
        for rel in sorted(model.relationships.values(), key=lambda r: r.id):
            if rel.source != current or rel.type not in {"Specialization", "Realization"}:
                continue
            target = model.elements.get(rel.target)
            if target is None or target.id in seen:
                continue
            # Only inherit from architectural building blocks in structural/service layers
            # (not Capabilities, Goals, or BusinessProcesses).
            if target.type == "Capability" or oracle.layer_of(target.type) == "Motivation":
                continue
            seen.add(target.id)
            ancestors.append(target.id)
            frontier.append(target.id)
    return sorted(ancestors)


# ------------------------------------------------------------------ APM TCO rollup


def _parse_decimal(raw: Any) -> Decimal | None:
    if raw is None or isinstance(raw, bool):
        return None
    text = str(raw).strip().replace(",", "")
    if not text:
        return None
    try:
        val = Decimal(text)
    except InvalidOperation:
        return None
    if not val.is_finite() or val < 0:
        return None
    return val


def tco_summary(model: dsl.Model, today: date | None = None, renewal_window_days: int = 90) -> dict[str, Any] | None:
    """Deterministic TCO rollup over optional ``annualRunCost`` properties.

    Returns ``None`` when no element records ``annualRunCost`` so repositories without
    cost data stay byte-identical.
    """
    today = today or date.today()
    priced: list[tuple[dsl.Element, Decimal]] = []
    unpriced_apps: list[str] = []
    renewals_soon: list[dict[str, Any]] = []

    apps = sorted((e for e in model.elements.values() if e.type == "ApplicationComponent"), key=lambda e: e.id)
    for el in sorted(model.elements.values(), key=lambda e: e.id):
        cost_val = _parse_decimal(el.properties.get("annualRunCost"))
        if cost_val is not None:
            priced.append((el, cost_val))
        elif el.type == "ApplicationComponent":
            unpriced_apps.append(el.id)
        renewal_raw = el.properties.get("contractRenewalDate", "").strip()
        if renewal_raw:
            try:
                renewal_day = datetime.strptime(renewal_raw, "%Y-%m-%d").date()
            except ValueError:
                renewal_day = None
            if renewal_day is not None:
                days_left = (renewal_day - today).days
                if days_left <= renewal_window_days:
                    renewals_soon.append(
                        {
                            "id": el.id,
                            "name": el.name,
                            "contractRenewalDate": renewal_raw,
                            "daysRemaining": days_left,
                            "annualRunCost": float(cost_val) if cost_val is not None else None,
                        }
                    )

    if not priced:
        return None

    cost_model = model.config.get("costModel") if isinstance(model.config.get("costModel"), dict) else {}
    currency = str(cost_model.get("currency") or "EUR")
    cost_by_id = {el.id: val for el, val in priced}
    total = sum((val for _el, val in priced), Decimal(0))

    by_time: dict[str, Decimal] = {}
    for app in apps:
        if app.id not in cost_by_id:
            continue
        quadrant = app.properties.get("timeDisposition") or "Unclassified"
        by_time[quadrant] = by_time.get(quadrant, Decimal(0)) + cost_by_id[app.id]

    cap_realizers = reports._capability_realizers(model)
    by_capability: dict[str, Decimal] = {}
    overlap_app_ids: set[str] = set()
    for cap_id, realizers in sorted(cap_realizers.items()):
        cap_sum = sum((cost_by_id[a.id] for a in realizers if a.id in cost_by_id), Decimal(0))
        if cap_sum > 0:
            by_capability[cap_id] = cap_sum
        if len(realizers) >= 2:
            overlap_app_ids.update(a.id for a in realizers if a.id in cost_by_id)
    overlap_cost = sum((cost_by_id[aid] for aid in sorted(overlap_app_ids)), Decimal(0))

    def fmt(val: Decimal) -> float:
        return float(val.quantize(Decimal("0.01")))

    return {
        "currency": currency,
        "totalAnnualRunCost": fmt(total),
        "pricedElements": len(priced),
        "unpricedApplications": sorted(unpriced_apps),
        "byTimeQuadrant": {k: fmt(v) for k, v in sorted(by_time.items())},
        "byCapability": {k: fmt(v) for k, v in sorted(by_capability.items())},
        "overlappingApplicationsCost": fmt(overlap_cost),
        "overlappingApplications": sorted(overlap_app_ids),
        "upcomingRenewals": sorted(renewals_soon, key=lambda r: (r["daysRemaining"], r["id"])),
    }


# ------------------------------------------------------------------ Integration catalog / ICD


INTEGRATION_REL_TYPES = frozenset({"Flow", "Serving", "Triggering"})
INTEGRATION_LAYERS = frozenset({"Application", "Technology", "Business"})


@dataclass
class InterfaceRow:
    id: str
    relationship_type: str
    source: str
    source_name: str
    source_owner: str
    target: str
    target_name: str
    target_owner: str
    pattern: str
    data_object: str = ""
    trust_crossing: str = ""
    sla: str = ""
    contract: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "relationshipType": self.relationship_type,
            "source": self.source,
            "sourceName": self.source_name,
            "sourceOwner": self.source_owner,
            "target": self.target,
            "targetName": self.target_name,
            "targetOwner": self.target_owner,
            "pattern": self.pattern,
            "dataObject": self.data_object,
            "trustCrossing": self.trust_crossing,
            "sla": self.sla,
            "contract": self.contract,
        }


@dataclass
class InterfacesReport:
    root: Path
    zone: str
    rows: list[InterfaceRow] = field(default_factory=list)
    shared_db: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "root": str(self.root),
            "zone": self.zone,
            "counts": {
                "interfaces": len(self.rows),
                "crossZone": sum(1 for r in self.rows if r.trust_crossing),
                "sharedDatabase": len(self.shared_db),
            },
            "rows": [r.as_dict() for r in self.rows],
            "sharedDatabase": list(self.shared_db),
        }


def _default_pattern(rel: dsl.Relationship) -> str:
    explicit = rel.properties.get("integrationPattern", "").strip()
    if explicit:
        return explicit
    if rel.type == "Flow":
        return "async-event"
    if rel.type == "Serving":
        return "sync-api"
    if rel.type == "Triggering":
        return "async-event"
    return "unspecified"


def interfaces(root: Path, zone: str = "approved") -> InterfacesReport:
    """Derive the Integration Control Document (ICD) matrix from model relationships."""
    if zone not in dsl.ZONES:
        raise ValueError(f"unknown zone '{zone}'; expected one of {', '.join(dsl.ZONES)}")
    model, _docs, _config = dsl.load_zone(root, zone)
    return _interfaces_from_model(root, zone, model)


def _interfaces_from_model(root: Path, zone: str, model: dsl.Model) -> InterfacesReport:
    rows: list[InterfaceRow] = []
    shared_db: list[dict[str, Any]] = []

    for rel in sorted(model.relationships.values(), key=lambda r: r.id):
        src = model.elements.get(rel.source)
        tgt = model.elements.get(rel.target)
        if src is None or tgt is None:
            continue
        explicit_pattern = rel.properties.get("integrationPattern", "").strip()
        is_integration = (
            (rel.type in INTEGRATION_REL_TYPES and oracle.layer_of(src.type) in INTEGRATION_LAYERS and oracle.layer_of(tgt.type) in INTEGRATION_LAYERS)
            or explicit_pattern == "shared-db"
        )
        if not is_integration:
            continue
        pattern = _default_pattern(rel)
        z_a = src.properties.get("trustZone", "").strip()
        z_b = tgt.properties.get("trustZone", "").strip()
        crossing = f"{z_a} -> {z_b}" if (z_a and z_b and z_a != z_b) else ""
        data_obj = rel.properties.get("dataObject", "").strip()
        if not data_obj and tgt.type == "DataObject":
            data_obj = tgt.id
        sla = rel.properties.get("sla", "").strip() or rel.properties.get("rto", "").strip()
        contract = rel.properties.get("apiSpec", "").strip() or rel.properties.get("contractRef", "").strip()
        row = InterfaceRow(
            id=rel.id,
            relationship_type=rel.type,
            source=src.id,
            source_name=src.name,
            source_owner=src.owner,
            target=tgt.id,
            target_name=tgt.name,
            target_owner=tgt.owner,
            pattern=pattern,
            data_object=data_obj,
            trust_crossing=crossing,
            sla=sla,
            contract=contract,
        )
        rows.append(row)
        if pattern == "shared-db":
            shared_db.append(
                {
                    "id": rel.id,
                    "source": src.id,
                    "target": tgt.id,
                    "detail": f"{src.id} -> {tgt.id} communicates via shared-db pattern",
                }
            )

    # Also detect implicit shared-database integration: a DataObject marked
    # `sharedDatabase: true` accessed by >= 2 distinct ApplicationComponents.
    data_accessors: dict[str, set[str]] = {}
    for rel in model.relationships.values():
        if rel.type != "Access":
            continue
        src = model.elements.get(rel.source)
        tgt = model.elements.get(rel.target)
        if src and tgt and src.type == "ApplicationComponent" and tgt.type == "DataObject":
            data_accessors.setdefault(tgt.id, set()).add(src.id)
    for data_id, apps in sorted(data_accessors.items()):
        data_el = model.elements[data_id]
        if len(apps) >= 2 and data_el.properties.get("sharedDatabase", "").strip().lower() == "true":
            shared_db.append(
                {
                    "id": data_id,
                    "source": ", ".join(sorted(apps)),
                    "target": data_id,
                    "detail": f"DataObject '{data_el.name}' is marked sharedDatabase and accessed by {', '.join(sorted(apps))}",
                }
            )

    return InterfacesReport(root=root, zone=zone, rows=rows, shared_db=shared_db)


def interfaces_table(report: InterfacesReport) -> tuple[list[str], list[list[str]]]:
    headers = [
        "Relationship", "Type", "Source", "Source Owner", "Target", "Target Owner",
        "Pattern", "Data Object", "Trust Crossing", "SLA / RTO", "Contract / Spec",
    ]
    rows = [
        [
            r.id, r.relationship_type, f"{r.source_name} ({r.source})", r.source_owner,
            f"{r.target_name} ({r.target})", r.target_owner, r.pattern,
            r.data_object, r.trust_crossing, r.sla, r.contract,
        ]
        for r in report.rows
    ]
    return headers, rows


def render_interfaces(report: InterfacesReport) -> str:
    lines = [
        ui.bold(f"Integration catalog (ICD) -- zone '{report.zone}' at {report.root}"),
        ui.dim(
            f"{len(report.rows)} integration(s), "
            f"{sum(1 for r in report.rows if r.trust_crossing)} trust-zone crossing(s), "
            f"{len(report.shared_db)} shared-database integration(s)"
        ),
        "",
    ]
    if not report.rows:
        lines.append(ui.dim("No integration relationships found in this zone."))
        return "\n".join(lines)
    for r in report.rows:
        cross = f"  [{ui.yellow(r.trust_crossing)}]" if r.trust_crossing else ""
        pat = ui.yellow(r.pattern) if r.pattern == "shared-db" else ui.cyan(r.pattern)
        lines.append(f"  {ui.bold(r.id)}  {r.source} {ui.arrow()} {r.target}  ({r.relationship_type}, {pat}){cross}")
        meta = []
        if r.data_object:
            meta.append(f"data: {r.data_object}")
        if r.sla:
            meta.append(f"sla: {r.sla}")
        if r.contract:
            meta.append(f"contract: {r.contract}")
        if r.source_owner or r.target_owner:
            meta.append(f"owners: {r.source_owner or '-'} -> {r.target_owner or '-'}")
        if meta:
            lines.append(f"      {ui.dim(' · '.join(meta))}")
    return "\n".join(lines)


# ------------------------------------------------------------------ ARB / HLD decision pack


@dataclass
class ArbPack:
    scope: str
    zone: str
    as_of: str
    markdown: str
    data: dict[str, Any] = field(default_factory=dict)


def arb_pack(
    root: Path,
    scope: str,
    zone: str = "approved",
    today: date | None = None,
    lang: str = i18n.DEFAULT,
) -> ArbPack:
    """Generate a deterministic Architecture Review Board (ARB / HLD) decision pack."""
    if zone not in dsl.ZONES:
        raise SolutionError(f"unknown zone '{zone}'; expected one of {', '.join(dsl.ZONES)}")
    if lang not in i18n.LANGUAGES:
        raise SolutionError(f"unknown language '{lang}'; expected one of {', '.join(i18n.LANGUAGES)}")
    today = today or date.today()
    model, _docs, _config = dsl.load_zone(root, zone)
    governance = govern.load(root)
    if scope not in model.elements:
        raise SolutionError(f"'{scope}' is not an element in the {zone} model")

    root_el = model.elements[scope]
    # Expand WorkPackage / Capability scopes to the elements they realize / impact.
    focus_ids = [scope]
    if root_el.type in {"WorkPackage", "Capability"}:
        for rel in sorted(model.relationships.values(), key=lambda r: r.id):
            if rel.type in {"Realization", "Assignment", "Aggregation", "Composition"}:
                if root_el.type == "WorkPackage" and rel.source == scope and rel.target in model.elements:
                    focus_ids.append(rel.target)
                elif root_el.type == "Capability" and rel.target == scope and rel.source in model.elements:
                    focus_ids.append(rel.source)
    focus_ids = list(dict.fromkeys(focus_ids))
    focus_set = set(focus_ids)

    # Capabilities touched directly or realized by any focused element.
    cap_ids: set[str] = {i for i in focus_ids if model.elements[i].type == "Capability"}
    for rel in model.relationships.values():
        if rel.type in {"Realization", "Assignment"} and rel.source in focus_set and rel.target in model.elements:
            if model.elements[rel.target].type == "Capability":
                cap_ids.add(rel.target)

    # ABB -> SBB inheritance widens binding targets.
    abb_map: dict[str, list[str]] = {}
    for fid in focus_ids:
        abbs = inherited_abb_ancestors(model, fid)
        if abbs:
            abb_map[fid] = abbs
    all_abb_ids = {aid for abbs in abb_map.values() for aid in abbs}
    binding_targets = focus_set | cap_ids | all_abb_ids

    obligations = [
        e
        for e in sorted(model.elements.values(), key=lambda e: e.id)
        if e.applies_to and set(e.applies_to) & binding_targets
    ]
    imp = impact.analyse(root, scope=scope, today=today, zone=zone)
    exp = security.exposure(root, zone=zone)
    exposed_by = [
        {"publicStart": s.start, "reachedInScope": sorted((focus_set & ({s.start} | {r.id for r in s.reached})))}
        for s in exp.surfaces
        if focus_set & ({s.start} | {r.id for r in s.reached})
    ]

    icd = _interfaces_from_model(root, zone, model)
    scoped_interfaces = [r for r in icd.rows if r.source in focus_set or r.target in focus_set]

    # Plateaus involving focused elements.
    membership = reports.plateau_membership(model)
    touched_plateaus = sorted(
        (p_id for p_id, members in membership.items() if set(members) & focus_set),
        key=lambda p: (model.elements[p].properties.get("plateauDate", "9999"), p),
    )

    decisions = [
        d
        for d in sorted(governance.decisions.values(), key=lambda d: d.id)
        if d.status in correspond.STANDING_DECISION_STATUSES and set(d.related_elements) & binding_targets
    ]
    dispensations = [
        d
        for d in sorted(governance.dispensations.values(), key=lambda d: d.id)
        if set(d.applies_to) & binding_targets and d.is_open(today)
    ]
    assumptions = [
        model.elements[eid]
        for eid in sorted(focus_set | {h.element for h in imp.affected})
        if eid in model.elements and model.elements[eid].assumed
    ]

    is_pl = lang == "pl"
    title = (
        f"# Pakiet decyzyjny ARB / HLD: {root_el.name} (`{scope}`)"
        if is_pl
        else f"# Architecture Review Board (ARB) / HLD Pack: {root_el.name} (`{scope}`)"
    )
    out: list[str] = [
        title,
        "",
        (
            f"*Wygenerowano z `{zone}` modelu **{model.name}**, stan na {today.isoformat()}.*"
            if is_pl
            else f"*Generated from the `{zone}` model of **{model.name}**, as of {today.isoformat()}.*"
        ),
        "",
        "## 1. Zakres i właściciel" if is_pl else "## 1. Scope and ownership",
        "",
        f"- **Element:** {root_el.name} (`{root_el.id}`, {root_el.type})",
        f"- **Owner:** {root_el.owner or 'unassigned'} · **Last reviewed:** {root_el.last_reviewed or 'never'}",
        f"- **Expanded scope ({len(focus_ids)}):** {', '.join(f'`{i}`' for i in focus_ids)}",
    ]
    if root_el.documentation:
        out += ["", root_el.documentation.strip()]

    out += ["", "## 2. Dotknięte zdolności biznesowe" if is_pl else "## 2. Affected business capabilities", ""]
    if cap_ids:
        for cid in sorted(cap_ids):
            cap = model.elements[cid]
            out.append(f"- **{cap.name}** (`{cap.id}`) — assessment: {cap.properties.get('assessment', '—')}")
    else:
        out.append("*Brak powiązanych zdolności.*" if is_pl else "*No capabilities directly linked to this scope.*")

    out += ["", "## 3. Mapa drogowa i stany plateau" if is_pl else "## 3. Baseline to target roadmap", ""]
    if touched_plateaus:
        for pid in touched_plateaus:
            p = model.elements[pid]
            pdate = p.properties.get("plateauDate", "undated")
            ov = p.plateau_overrides if hasattr(p, "plateau_overrides") else {}
            scoped_ov = {k: v for k, v in ov.items() if k in focus_set}
            ov_note = f" — overrides: {json.dumps(scoped_ov, sort_keys=True)}" if scoped_ov else ""
            out.append(f"- **{p.name}** (`{pid}`, {pdate}){ov_note}")
    else:
        out.append("*Brak przypisanych stanów plateau.*" if is_pl else "*Not scheduled in any Plateau.*")

    out += ["", "## 4. Integracje i kontrakty" if is_pl else "## 4. Integrations and interfaces", ""]
    if scoped_interfaces:
        out += [
            "| ID | Source | Target | Pattern | Trust crossing | SLA |",
            "|---|---|---|---|---|---|",
        ]
        for r in scoped_interfaces:
            out.append(
                f"| `{r.id}` | `{r.source}` | `{r.target}` | {r.pattern} | {r.trust_crossing or '—'} | {r.sla or '—'} |"
            )
    else:
        out.append("*Brak integracji w tym zakresie.*" if is_pl else "*No integration edges touch this scope.*")

    out += ["", "## 5. Analiza wpływu (Impact & TOGAF Phase H)" if is_pl else "## 5. Change impact and TOGAF Phase H triage", ""]
    out.append(
        f"- **Affected elements:** {len(imp.affected)} · **Stakeholder groups:** {len(imp.stakeholders)} "
        f"· **Mechanical class:** `{imp.triage_class}`"
    )
    if imp.stakeholders:
        out.append("- **Stakeholders to consult:** " + ", ".join(s["name"] for s in imp.stakeholders))

    out += ["", "## 6. Bezpieczeństwo i powierzchnia ataku" if is_pl else "## 6. Security posture and attack surface", ""]
    if exposed_by:
        for item in exposed_by:
            out.append(f"- Reachable from public element `{item['publicStart']}` -> {', '.join(f'`{x}`' for x in item['reachedInScope'])}")
    else:
        out.append("*Poza zasięgiem elementów `exposure: public`.*" if is_pl else "*Not on a reach path from any `exposure: public` element.*")

    out += ["", "## 7. Wiążące zobowiązania, standardy, ADR-y i odstępstwa" if is_pl else "## 7. Governing obligations, standards, ADRs and waivers", ""]
    if obligations:
        for ob in obligations:
            direct = sorted(set(ob.applies_to) & (focus_set | cap_ids))
            inherited = sorted(set(ob.applies_to) & all_abb_ids)
            tag = (
                f"inherited via ABB {', '.join(f'`{x}`' for x in inherited)}"
                if inherited and not direct
                else f"binds {', '.join(f'`{x}`' for x in direct)}"
            )
            out.append(f"- **{ob.name}** ({ob.type}, `{ob.id}`; {tag})")
    else:
        out.append("*Brak wiążących zobowiązań.*" if is_pl else "*No binding obligations recorded.*")

    std_ids = sorted({s for fid in focus_ids for s in model.elements[fid].standards})
    if std_ids:
        out.append("- **Standards claimed:** " + ", ".join(f"`{s}`" for s in std_ids))
    if decisions:
        out.append("- **Standing decisions:** " + ", ".join(f"`{d.id}` ({d.title})" for d in decisions))
    if dispensations:
        out.append(
            "- **Open dispensations:** "
            + ", ".join(f"`{d.id}` (expires {d.expires})" for d in dispensations)
        )

    out += ["", "## 8. Otwarte założenia dla ARB" if is_pl else "## 8. Open assumptions for ARB sign-off", ""]
    if assumptions:
        for a in assumptions:
            out.append(f"- **{a.name}** (`{a.id}`, {a.type}): {a.rationale}")
    else:
        out.append("*Brak zadeklarowanych założeń w tym zakresie.*" if is_pl else "*No declared assumptions in scope.*")

    payload = {
        "scope": scope,
        "zone": zone,
        "asOf": today.isoformat(),
        "focusIds": focus_ids,
        "capabilities": sorted(cap_ids),
        "abbAncestors": abb_map,
        "plateaus": touched_plateaus,
        "interfaces": [r.as_dict() for r in scoped_interfaces],
        "impact": imp.as_dict(),
        "exposedBy": exposed_by,
        "obligations": [o.id for o in obligations],
        "standards": std_ids,
        "decisions": [d.id for d in decisions],
        "dispensations": [d.id for d in dispensations],
        "assumptions": [a.id for a in assumptions],
    }
    return ArbPack(scope=scope, zone=zone, as_of=today.isoformat(), markdown="\n".join(out) + "\n", data=payload)


# ------------------------------------------------------------------ OpenAPI / AsyncAPI intake


@dataclass
class ApiIntakeReport:
    source: str
    target: str
    sha256: str
    kind: str  # openapi | asyncapi
    spec_version: str
    title: str
    operations: int = 0
    security_schemes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "sourceSha256": self.sha256,
            "target": self.target,
            "kind": self.kind,
            "specVersion": self.spec_version,
            "title": self.title,
            "operations": self.operations,
            "securitySchemes": list(self.security_schemes),
        }


_HTTP_METHODS = ("get", "post", "put", "patch", "delete", "head", "options")


def _parse_api_spec(path: Path, raw_text: str) -> tuple[str, str, str, list[dict[str, str]], list[str]]:
    try:
        data = json.loads(raw_text) if path.suffix.lower() == ".json" else dsl.load_yaml(raw_text)
    except Exception as exc:
        raise SolutionError(f"{path.name}: cannot parse API specification: {exc}") from exc
    if not isinstance(data, dict):
        raise SolutionError(f"{path.name}: top level must be a mapping/object")

    info = data.get("info") if isinstance(data.get("info"), dict) else {}
    title = str(info.get("title") or path.stem)
    rows: list[dict[str, str]] = []
    schemes: list[str] = []

    if "openapi" in data or "swagger" in data:
        kind = "openapi"
        version = str(data.get("openapi") or data.get("swagger") or "")
        comps = data.get("components") if isinstance(data.get("components"), dict) else {}
        raw_schemes = comps.get("securitySchemes") or data.get("securityDefinitions") or {}
        if isinstance(raw_schemes, dict):
            schemes = sorted(str(k) for k in raw_schemes)
        paths = data.get("paths") if isinstance(data.get("paths"), dict) else {}
        for endpoint, item in sorted(paths.items()):
            if not isinstance(item, dict):
                continue
            for method in _HTTP_METHODS:
                op = item.get(method)
                if not isinstance(op, dict):
                    continue
                sec = op.get("security") or data.get("security") or []
                sec_names = sorted(
                    {k for entry in sec if isinstance(entry, dict) for k in entry}
                )
                rows.append(
                    {
                        "method": method.upper(),
                        "path": str(endpoint),
                        "operationId": str(op.get("operationId") or ""),
                        "summary": str(op.get("summary") or op.get("description") or "").splitlines()[0]
                        if (op.get("summary") or op.get("description"))
                        else "",
                        "security": ", ".join(sec_names) or "none",
                    }
                )
        return kind, version, title, rows, schemes

    if "asyncapi" in data:
        kind = "asyncapi"
        version = str(data.get("asyncapi") or "")
        comps = data.get("components") if isinstance(data.get("components"), dict) else {}
        raw_schemes = comps.get("securitySchemes") or {}
        if isinstance(raw_schemes, dict):
            schemes = sorted(str(k) for k in raw_schemes)
        channels = data.get("channels") if isinstance(data.get("channels"), dict) else {}
        for ch_name, ch in sorted(channels.items()):
            if not isinstance(ch, dict):
                continue
            address = str(ch.get("address") or ch_name)
            # AsyncAPI v2: publish/subscribe on channel; v3: operations at root or messages on channel.
            matched_v2 = False
            for action in ("publish", "subscribe"):
                op = ch.get(action)
                if isinstance(op, dict):
                    matched_v2 = True
                    rows.append(
                        {
                            "method": action.upper(),
                            "path": address,
                            "operationId": str(op.get("operationId") or ""),
                            "summary": str(op.get("summary") or ch.get("description") or "").splitlines()[0]
                            if (op.get("summary") or ch.get("description"))
                            else "",
                            "security": ", ".join(schemes) or "none",
                        }
                    )
            if not matched_v2:
                rows.append(
                    {
                        "method": "CHANNEL",
                        "path": address,
                        "operationId": str(ch_name),
                        "summary": str(ch.get("description") or "").splitlines()[0] if ch.get("description") else "",
                        "security": ", ".join(schemes) or "none",
                    }
                )
        return kind, version, title, rows, schemes

    raise SolutionError(f"{path.name}: unrecognised API specification (expected openapi, swagger, or asyncapi key)")


def _md_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\r\n", " ").replace("\n", " ").replace("\r", " ").strip()


def intake_api(source: Path, out: Path, overwrite: bool = False) -> ApiIntakeReport:
    """Convert an OpenAPI 3.x / Swagger 2.0 / AsyncAPI 2.x-3.x spec into a citable source document."""
    if not source.is_file():
        raise SolutionError(f"{source} does not exist")
    if out.exists() and not overwrite:
        raise SolutionError(f"{out} already exists -- re-run with --overwrite once you have checked the diff")
    raw = source.read_bytes()
    if not raw.strip():
        raise SolutionError(f"{source.name} is empty")
    text = raw.decode("utf-8-sig", errors="replace")
    kind, spec_version, title, rows, schemes = _parse_api_spec(source, text)
    report = ApiIntakeReport(
        source=source.name,
        target=str(out),
        sha256=hashlib.sha256(raw).hexdigest(),
        kind=kind,
        spec_version=spec_version,
        title=title,
        operations=len(rows),
        security_schemes=schemes,
    )
    lines = [
        f"# {title} ({report.source})",
        "",
        "> Converted from an API specification by `python -m easkills intake-api`. Do not edit: "
        "re-run the conversion instead, so verified quotes stay traceable to the original bytes.",
        "",
        f"- **Source file:** `{report.source}`",
        f"- **SHA-256:** `{report.sha256}`",
        f"- **Spec format:** `{report.kind}` {report.spec_version}",
        f"- **Operations / channels:** {report.operations}",
        f"- **Security schemes:** {', '.join(schemes) if schemes else 'none'}",
        "",
        "| Method / Action | Path / Channel | Operation ID | Security | Summary |",
        "|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {_md_cell(r['method'])} | {_md_cell(r['path'])} | {_md_cell(r['operationId'])} | "
            f"{_md_cell(r['security'])} | {_md_cell(r['summary'])} |"
        )
    lines.append("")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    return report


def extract_api_tokens(path: Path) -> tuple[list[tuple[str, str]], str]:
    """Return ``([(token, version), ...], error)`` for ``check --openapi``."""
    try:
        raw = path.read_bytes()
        text = raw.decode("utf-8-sig", errors="replace")
        kind, spec_version, _title, rows, schemes = _parse_api_spec(path, text)
    except (OSError, SolutionError) as exc:
        return [], str(exc)
    tokens: list[tuple[str, str]] = [(f"format:{kind}", spec_version)]
    for scheme in schemes:
        tokens.append((f"security:{scheme.lower()}", spec_version))
    for r in rows:
        tokens.append((f"{r['method'].lower()}:{r['path'].lower()}", spec_version))
    return sorted(set(tokens)), ""


# ------------------------------------------------------------------ SaaS / Shadow IT discovery


def saas_shadow_delta(root: Path, csv_path: Path) -> dict[str, Any]:
    """Compare an IdP/SSO or spend CSV export against approved applications & entity aliases."""
    if not csv_path.is_file():
        raise SolutionError(f"{csv_path} does not exist")
    raw = csv_path.read_bytes()
    text, _enc = tabular._decode(raw)
    delimiter = tabular._pick_delimiter(text)
    rows = [r for r in csv.reader(io.StringIO(text), delimiter=delimiter) if any(c.strip() for c in r)]
    if len(rows) < 2:
        raise SolutionError(f"{csv_path.name} must contain a header row and at least one data row")

    header = [h.strip().lower() for h in rows[0]]
    name_col = next(
        (i for i, h in enumerate(header) if any(k in h for k in ("app", "service", "product", "vendor", "saas", "name"))),
        0,
    )
    model, _docs, _cfg = dsl.load(root, "approved")
    register, _rdocs, _edoc = facts_mod.load(root)

    known_terms: set[str] = set()
    for el in model.elements.values():
        known_terms.add(_normalize(el.name))
        known_terms.add(_normalize(el.id))
    for ent in register.entities.values():
        known_terms.add(_normalize(ent.name))
        for alias in ent.aliases:
            known_terms.add(_normalize(alias))
    known_terms.discard("")

    observed: list[str] = []
    shadow: list[str] = []
    matched: list[str] = []
    seen_norm: set[str] = set()
    for row in rows[1:]:
        if name_col >= len(row):
            continue
        raw_name = row[name_col].strip()
        norm = _normalize(raw_name)
        if not norm or norm in seen_norm:
            continue
        seen_norm.add(norm)
        observed.append(raw_name)
        if norm in known_terms:
            matched.append(raw_name)
        else:
            shadow.append(raw_name)

    return {
        "source": str(csv_path),
        "columnUsed": rows[0][name_col].strip(),
        "observed": len(observed),
        "known": sorted(matched),
        "shadowCandidates": sorted(shadow),
    }
