"""Deterministic BPMN 2.0 XML intake (Phase 10C).

Converts a standard BPMN 2.0 XML diagram (``<definitions>``) into a SHA-256-pinned
citable Markdown source document under ``facts/sources/``, preserving participants,
lanes, tasks/activities, events, gateways, sequence flows and message flows.

With ``--stage``, also writes a skeletal ArchiMate staging proposal under
``model/staging/proposed-bpmn-<slug>.yaml`` (``BusinessRole`` for lanes,
``BusinessActor`` for unlaned participants, ``BusinessProcess`` for activities,
``BusinessEvent`` for events, plus ``Assignment``, ``Triggering`` and ``Flow``
relationships) citing verbatim lines in the generated Markdown source so provenance
verification passes out of the box.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from lxml import etree

from . import dsl, genschema


class BpmnError(RuntimeError):
    pass


TASK_TAGS = frozenset(
    {
        "task",
        "userTask",
        "serviceTask",
        "scriptTask",
        "businessRuleTask",
        "manualTask",
        "sendTask",
        "receiveTask",
        "subProcess",
        "callActivity",
    }
)
EVENT_TAGS = frozenset(
    {
        "startEvent",
        "endEvent",
        "intermediateCatchEvent",
        "intermediateThrowEvent",
        "boundaryEvent",
    }
)
GATEWAY_TAGS = frozenset(
    {
        "exclusiveGateway",
        "parallelGateway",
        "inclusiveGateway",
        "eventBasedGateway",
        "complexGateway",
    }
)


@dataclass
class BpmnIntakeReport:
    source: str
    target: str
    sha256: str
    processes: int = 0
    participants: int = 0
    lanes: int = 0
    tasks: int = 0
    events: int = 0
    gateways: int = 0
    sequence_flows: int = 0
    message_flows: int = 0
    staged_path: str = ""
    staged_elements: int = 0
    staged_relationships: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "target": self.target,
            "sha256": self.sha256,
            "counts": {
                "processes": self.processes,
                "participants": self.participants,
                "lanes": self.lanes,
                "tasks": self.tasks,
                "events": self.events,
                "gateways": self.gateways,
                "sequenceFlows": self.sequence_flows,
                "messageFlows": self.message_flows,
            },
            "stagedPath": self.staged_path,
            "stagedElements": self.staged_elements,
            "stagedRelationships": self.staged_relationships,
        }


def _local(tag: Any) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _slug(raw: str, prefix: str = "") -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", raw.strip().lower()).strip("-")
    if not cleaned:
        cleaned = "item"
    out = f"{prefix}-{cleaned}" if prefix else cleaned
    return out[: genschema.SLUG_MAX_LENGTH].rstrip("-")


def _unique_slug(base: str, used: set[str]) -> str:
    candidate = base[: genschema.SLUG_MAX_LENGTH].rstrip("-")
    if candidate not in used:
        used.add(candidate)
        return candidate
    idx = 2
    while True:
        suffix = f"-{idx}"
        cand = candidate[: genschema.SLUG_MAX_LENGTH - len(suffix)].rstrip("-") + suffix
        if cand not in used:
            used.add(cand)
            return cand
        idx += 1


def _md_cell(text: str) -> str:
    return " ".join(text.replace("|", "\\|").splitlines()).strip() or "—"


def _parse_bpmn(source: Path) -> dict[str, Any]:
    raw = source.read_bytes()
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
    try:
        tree = etree.fromstring(raw, parser=parser)
    except etree.XMLSyntaxError as exc:
        raise BpmnError(f"{source.name} is not valid XML: {exc}") from exc

    if _local(tree.tag) != "definitions":
        raise BpmnError(f"{source.name} root element is <{_local(tree.tag)}>, expected BPMN 2.0 <definitions>")

    participants: list[dict[str, str]] = []
    lanes: list[dict[str, Any]] = []
    node_to_lane: dict[str, str] = {}
    processes: list[dict[str, str]] = []
    nodes: dict[str, dict[str, str]] = {}
    sequence_flows: list[dict[str, str]] = []
    message_flows: list[dict[str, str]] = []

    for elem in tree.iter():
        tag = _local(elem.tag)
        eid = (elem.get("id") or "").strip()
        name = " ".join((elem.get("name") or "").split())

        if tag == "participant":
            participants.append(
                {
                    "id": eid or f"participant-{len(participants) + 1}",
                    "name": name or eid or f"Participant {len(participants) + 1}",
                    "processRef": (elem.get("processRef") or "").strip(),
                }
            )
        elif tag == "messageFlow":
            message_flows.append(
                {
                    "id": eid or f"mflow-{len(message_flows) + 1}",
                    "name": name,
                    "sourceRef": (elem.get("sourceRef") or "").strip(),
                    "targetRef": (elem.get("targetRef") or "").strip(),
                }
            )
        elif tag == "process":
            proc_id = eid or f"process-{len(processes) + 1}"
            processes.append({"id": proc_id, "name": name or proc_id})
            # Walk children of this process
            for child in elem.iter():
                ctag = _local(child.tag)
                cid = (child.get("id") or "").strip()
                cname = " ".join((child.get("name") or "").split())
                if ctag == "lane":
                    lane_id = cid or f"lane-{len(lanes) + 1}"
                    lane_name = cname or lane_id
                    refs: list[str] = []
                    for ref_el in child:
                        if _local(ref_el.tag) == "flowNodeRef" and ref_el.text and ref_el.text.strip():
                            ref_id = ref_el.text.strip()
                            refs.append(ref_id)
                            node_to_lane[ref_id] = lane_id
                    lanes.append({"id": lane_id, "name": lane_name, "processId": proc_id, "refs": refs})
                elif ctag in TASK_TAGS or ctag in EVENT_TAGS or ctag in GATEWAY_TAGS:
                    nid = cid or f"{ctag}-{len(nodes) + 1}"
                    category = "task" if ctag in TASK_TAGS else ("event" if ctag in EVENT_TAGS else "gateway")
                    nodes[nid] = {
                        "id": nid,
                        "name": cname or nid,
                        "bpmnType": ctag,
                        "category": category,
                        "processId": proc_id,
                    }
                elif ctag == "sequenceFlow":
                    cond = ""
                    for sub in child:
                        if _local(sub.tag) == "conditionExpression" and sub.text:
                            cond = " ".join(sub.text.split())
                            break
                    sequence_flows.append(
                        {
                            "id": cid or f"sflow-{len(sequence_flows) + 1}",
                            "name": cname,
                            "sourceRef": (child.get("sourceRef") or "").strip(),
                            "targetRef": (child.get("targetRef") or "").strip(),
                            "condition": cond,
                            "processId": proc_id,
                        }
                    )

    if not (processes or participants or nodes):
        raise BpmnError(f"{source.name} contains no BPMN processes, participants, or flow nodes")

    return {
        "sha256": hashlib.sha256(raw).hexdigest(),
        "processes": processes,
        "participants": participants,
        "lanes": lanes,
        "node_to_lane": node_to_lane,
        "nodes": nodes,
        "sequence_flows": sequence_flows,
        "message_flows": message_flows,
    }


def _resolve_target(root: Path, out: Path | None, default_rel: Path) -> Path:
    target = (out if out is not None else root / default_rel)
    if not target.is_absolute():
        target = root / target
    resolved_root = root.resolve()
    resolved_target = target.resolve()
    if not resolved_target.is_relative_to(resolved_root):
        raise BpmnError(f"output path '{target}' resolves outside repository root '{root}'")
    return target


def intake_bpmn(
    root: Path,
    source: Path,
    out: Path | None = None,
    overwrite: bool = False,
    stage: bool = False,
) -> BpmnIntakeReport:
    """Convert a BPMN 2.0 XML file into a citable Markdown source (and optional staging YAML)."""
    if not source.is_file():
        raise BpmnError(f"{source} does not exist")

    parsed = _parse_bpmn(source)
    stem_slug = _slug(source.stem)
    target = _resolve_target(root, out, Path("facts") / "sources" / f"{stem_slug}.md")
    if target.exists() and not overwrite:
        raise BpmnError(f"{target} already exists -- pass --overwrite to replace it")

    rel_target = target.resolve().relative_to(root.resolve()).as_posix()
    lanes_by_id = {l["id"]: l for l in parsed["lanes"]}
    nodes = parsed["nodes"]
    tasks = [n for n in nodes.values() if n["category"] == "task"]
    events = [n for n in nodes.values() if n["category"] == "event"]
    gateways = [n for n in nodes.values() if n["category"] == "gateway"]

    title = parsed["processes"][0]["name"] if len(parsed["processes"]) == 1 else source.stem
    lines: list[str] = [
        f"# BPMN 2.0 Process: {title} ({source.name})",
        "",
        "> Converted from BPMN 2.0 XML by `python -m easkills intake-bpmn`. Do not edit: "
        "re-run the conversion instead, so verified quotes stay traceable to the original bytes.",
        "",
        f"- **Source file:** `{source.name}`",
        f"- **SHA-256:** `{parsed['sha256']}`",
        f"- **Processes:** {len(parsed['processes'])} · **Participants:** {len(parsed['participants'])} · "
        f"**Lanes:** {len(parsed['lanes'])} · **Activities:** {len(tasks)} · "
        f"**Events:** {len(events)} · **Gateways:** {len(gateways)}",
        "",
    ]

    if parsed["participants"]:
        lines += [
            "## Participants / Pools",
            "",
            "| ID | Name | Process Ref |",
            "|---|---|---|",
        ]
        for p in sorted(parsed["participants"], key=lambda r: r["id"]):
            lines.append(f"| {_md_cell(p['id'])} | {_md_cell(p['name'])} | {_md_cell(p['processRef'])} |")
        lines.append("")

    if parsed["lanes"]:
        lines += [
            "## Lanes / Roles",
            "",
            "| ID | Lane Name | Process | Flow Nodes |",
            "|---|---|---|---|",
        ]
        for l in sorted(parsed["lanes"], key=lambda r: r["id"]):
            lines.append(
                f"| {_md_cell(l['id'])} | {_md_cell(l['name'])} | {_md_cell(l['processId'])} | {len(l['refs'])} |"
            )
        lines.append("")

    if nodes:
        lines += [
            "## Flow Nodes (Activities, Events, Gateways)",
            "",
            "| ID | BPMN Type | Name | Lane | Process |",
            "|---|---|---|---|---|",
        ]
        for nid in sorted(nodes):
            n = nodes[nid]
            lane_id = parsed["node_to_lane"].get(nid, "")
            lane_name = lanes_by_id[lane_id]["name"] if lane_id in lanes_by_id else ""
            lines.append(
                f"| {_md_cell(n['id'])} | {_md_cell(n['bpmnType'])} | {_md_cell(n['name'])} | "
                f"{_md_cell(lane_name)} | {_md_cell(n['processId'])} |"
            )
        lines.append("")

    if parsed["sequence_flows"]:
        lines += [
            "## Sequence Flows",
            "",
            "| ID | Source | Target | Label / Condition |",
            "|---|---|---|---|",
        ]
        for sf in sorted(parsed["sequence_flows"], key=lambda r: r["id"]):
            src_name = nodes[sf["sourceRef"]]["name"] if sf["sourceRef"] in nodes else sf["sourceRef"]
            tgt_name = nodes[sf["targetRef"]]["name"] if sf["targetRef"] in nodes else sf["targetRef"]
            cond = sf["name"] or sf["condition"]
            lines.append(
                f"| {_md_cell(sf['id'])} | {_md_cell(src_name)} (`{_md_cell(sf['sourceRef'])}`) | "
                f"{_md_cell(tgt_name)} (`{_md_cell(sf['targetRef'])}`) | {_md_cell(cond)} |"
            )
        lines.append("")

    if parsed["message_flows"]:
        lines += [
            "## Message Flows",
            "",
            "| ID | Source | Target | Message |",
            "|---|---|---|---|",
        ]
        for mf in sorted(parsed["message_flows"], key=lambda r: r["id"]):
            lines.append(
                f"| {_md_cell(mf['id'])} | {_md_cell(mf['sourceRef'])} | "
                f"{_md_cell(mf['targetRef'])} | {_md_cell(mf['name'])} |"
            )
        lines.append("")

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines), encoding="utf-8", newline="\n")

    report = BpmnIntakeReport(
        source=source.name,
        target=str(target),
        sha256=parsed["sha256"],
        processes=len(parsed["processes"]),
        participants=len(parsed["participants"]),
        lanes=len(parsed["lanes"]),
        tasks=len(tasks),
        events=len(events),
        gateways=len(gateways),
        sequence_flows=len(parsed["sequence_flows"]),
        message_flows=len(parsed["message_flows"]),
    )

    if stage:
        stage_path, n_el, n_rel = _write_staging_proposal(root, stem_slug, rel_target, parsed, overwrite=overwrite)
        report.staged_path = str(stage_path)
        report.staged_elements = n_el
        report.staged_relationships = n_rel

    return report


def _write_staging_proposal(
    root: Path,
    stem_slug: str,
    rel_md: str,
    parsed: dict[str, Any],
    overwrite: bool = False,
) -> tuple[Path, int, int]:
    """Emit a skeletal ArchiMate proposal in ``model/staging/`` citing the generated Markdown."""
    stage_path = _resolve_target(root, None, Path("model") / "staging" / f"proposed-bpmn-{stem_slug}.yaml")
    if stage_path.exists() and not overwrite:
        raise BpmnError(f"{stage_path} already exists -- pass --overwrite to replace it")

    used_ids: set[str] = set()
    elements: list[dict[str, Any]] = []
    relationships: list[dict[str, Any]] = []
    bpmn_to_arch_id: dict[str, str] = {}
    lanes_by_id = {l["id"]: l for l in parsed["lanes"]}
    nodes = parsed["nodes"]

    # Lanes -> BusinessRole
    for l in sorted(parsed["lanes"], key=lambda r: r["id"]):
        aid = _unique_slug(_slug(l["name"], "role"), used_ids)
        bpmn_to_arch_id[l["id"]] = aid
        quote = f"| {_md_cell(l['id'])} | {_md_cell(l['name'])} | {_md_cell(l['processId'])} | {len(l['refs'])} |"
        elements.append(
            {
                "id": aid,
                "type": "BusinessRole",
                "name": l["name"][:120],
                "properties": {"bpmnId": l["id"], "bpmnType": "lane"},
                "provenance": [{"file": rel_md, "quote": quote}],
            }
        )

    # Participants without lanes in their process -> BusinessActor
    laned_procs = {l["processId"] for l in parsed["lanes"]}
    for p in sorted(parsed["participants"], key=lambda r: r["id"]):
        if p["processRef"] and p["processRef"] in laned_procs:
            continue
        aid = _unique_slug(_slug(p["name"], "actor"), used_ids)
        bpmn_to_arch_id[p["id"]] = aid
        quote = f"| {_md_cell(p['id'])} | {_md_cell(p['name'])} | {_md_cell(p['processRef'])} |"
        elements.append(
            {
                "id": aid,
                "type": "BusinessActor",
                "name": p["name"][:120],
                "properties": {"bpmnId": p["id"], "bpmnType": "participant"},
                "provenance": [{"file": rel_md, "quote": quote}],
            }
        )

    # Tasks -> BusinessProcess; Events -> BusinessEvent
    for nid in sorted(nodes):
        n = nodes[nid]
        if n["category"] == "gateway":
            continue
        arch_type = "BusinessProcess" if n["category"] == "task" else "BusinessEvent"
        prefix = "proc" if n["category"] == "task" else "evt"
        aid = _unique_slug(_slug(n["name"], prefix), used_ids)
        bpmn_to_arch_id[nid] = aid
        lane_id = parsed["node_to_lane"].get(nid, "")
        lane_name = lanes_by_id[lane_id]["name"] if lane_id in lanes_by_id else ""
        quote = (
            f"| {_md_cell(n['id'])} | {_md_cell(n['bpmnType'])} | {_md_cell(n['name'])} | "
            f"{_md_cell(lane_name)} | {_md_cell(n['processId'])} |"
        )
        elements.append(
            {
                "id": aid,
                "type": arch_type,
                "name": n["name"][:120],
                "properties": {"bpmnId": n["id"], "bpmnType": n["bpmnType"]},
                "provenance": [{"file": rel_md, "quote": quote}],
            }
        )
        if lane_id and lane_id in bpmn_to_arch_id and arch_type == "BusinessProcess":
            rel_id = _unique_slug(_slug(f"assign-{lane_id}-{nid}", "rel"), used_ids)
            relationships.append(
                {
                    "id": rel_id,
                    "type": "Assignment",
                    "source": bpmn_to_arch_id[lane_id],
                    "target": aid,
                    "provenance": [{"file": rel_md, "quote": quote}],
                }
            )

    # Sequence flows: connect directly mapped endpoints, collapsing through gateways
    outgoing: dict[str, list[dict[str, str]]] = {}
    for sf in parsed["sequence_flows"]:
        outgoing.setdefault(sf["sourceRef"], []).append(sf)

    seen_edges: set[tuple[str, str, str]] = set()
    for sf in sorted(parsed["sequence_flows"], key=lambda r: r["id"]):
        src_bpmn = sf["sourceRef"]
        if src_bpmn not in bpmn_to_arch_id:
            continue
        # BFS through gateway nodes to find concrete downstream task/event targets
        targets: list[tuple[str, dict[str, str]]] = []
        queue = [(sf["targetRef"], sf)]
        visited = {src_bpmn}
        while queue:
            cur, flow = queue.pop(0)
            if cur in visited:
                continue
            visited.add(cur)
            if cur in bpmn_to_arch_id:
                targets.append((cur, flow))
            elif cur in nodes and nodes[cur]["category"] == "gateway":
                for nxt in outgoing.get(cur, []):
                    queue.append((nxt["targetRef"], sf))

        src_name = nodes[sf["sourceRef"]]["name"] if sf["sourceRef"] in nodes else sf["sourceRef"]
        tgt_name = nodes[sf["targetRef"]]["name"] if sf["targetRef"] in nodes else sf["targetRef"]
        cond = sf["name"] or sf["condition"]
        quote = (
            f"| {_md_cell(sf['id'])} | {_md_cell(src_name)} (`{_md_cell(sf['sourceRef'])}`) | "
            f"{_md_cell(tgt_name)} (`{_md_cell(sf['targetRef'])}`) | {_md_cell(cond)} |"
        )
        for tgt_bpmn, _flow in targets:
            src_a = bpmn_to_arch_id[src_bpmn]
            tgt_a = bpmn_to_arch_id[tgt_bpmn]
            if src_a == tgt_a:
                continue
            key = ("Triggering", src_a, tgt_a)
            if key in seen_edges:
                continue
            seen_edges.add(key)
            rel_id = _unique_slug(_slug(f"trig-{src_bpmn}-{tgt_bpmn}", "rel"), used_ids)
            relationships.append(
                {
                    "id": rel_id,
                    "type": "Triggering",
                    "source": src_a,
                    "target": tgt_a,
                    "provenance": [{"file": rel_md, "quote": quote}],
                }
            )

    doc: dict[str, Any] = {"elements": elements}
    if relationships:
        doc["relationships"] = relationships

    stage_path.parent.mkdir(parents=True, exist_ok=True)
    header = (
        f"# Skeletal ArchiMate proposal derived from BPMN 2.0 ({rel_md}).\n"
        "# Review, add owners/lastReviewed, link to Capabilities, and validate before promoting.\n"
    )
    stage_path.write_text(
        header + yaml.safe_dump(doc, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
        newline="\n",
    )
    return stage_path, len(elements), len(relationships)
