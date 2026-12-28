"""Interactive offline static HTML portal generator (Phase 10C).

Builds a self-contained, zero-CDN, deterministic static bundle under ``build/portal/``
(or ``--out``):

* ``index.html`` — single-page interactive EA browser (works both over HTTP and opened
  directly via ``file:///`` because the JSON payload is also embedded in an inert
  ``<script type="application/json">`` block).
* ``style.css`` — clean responsive layout, TIME 2x2 grid, capability heatmap tiles,
  evidence & governance side inspector drawer.
* ``app.js`` — zero-dependency client-side interactivity: clickable SVG nodes with
  provenance quotes, impact & exposure path highlighting, live faceted search/filter,
  capability heatmap switcher, TIME matrix, RTM, ICD interfaces, CRUD matrix, roadmap,
  glossary, and EA debt register.
* ``data.json`` — machine-readable snapshot of the portal payload.
* ``views/*.svg`` (and ``views/roadmap.svg`` when plateaus exist) — standalone SVGs
  with ``data-element-id`` hooks.
"""

from __future__ import annotations

import html
import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from . import (
    __version__,
    analyst,
    correspond,
    data_arch,
    dsl,
    facts as facts_mod,
    govern,
    i18n,
    impact as impact_mod,
    oracle,
    query as query_mod,
    render as render_mod,
    reports,
    security,
    solution,
)


class PortalError(RuntimeError):
    pass


@dataclass
class PortalBuildResult:
    out_dir: Path
    zone: str
    as_of: str
    lang: str
    files: list[Path] = field(default_factory=list)
    elements: int = 0
    views: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "outDir": str(self.out_dir),
            "zone": self.zone,
            "asOf": self.as_of,
            "lang": self.lang,
            "elements": self.elements,
            "views": self.views,
            "files": [str(p) for p in self.files],
        }


def _resolve_provenance(
    element: dsl.Element, register: facts_mod.FactRegister
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for prov in element.provenance:
        if prov.fact:
            fact = register.facts.get(prov.fact)
            if fact is not None:
                for q in fact.provenance:
                    items.append(
                        {
                            "fact": fact.id,
                            "statement": fact.statement,
                            "file": q.file,
                            "quote": q.quote,
                        }
                    )
            else:
                items.append({"fact": prov.fact, "statement": "", "file": "", "quote": ""})
        else:
            items.append({"fact": "", "statement": "", "file": prov.file, "quote": prov.quote})
    return items


def _build_payload(
    root: Path,
    zone: str = "approved",
    today: date | None = None,
    lang: str = i18n.DEFAULT,
) -> tuple[dict[str, Any], dict[str, str], str]:
    if zone not in dsl.ZONES:
        raise PortalError(f"unknown zone '{zone}'; expected one of {', '.join(dsl.ZONES)}")
    if lang not in i18n.LANGUAGES:
        raise PortalError(f"unknown language '{lang}'; expected one of {', '.join(i18n.LANGUAGES)}")
    today = today or date.today()

    model, _docs, config = dsl.load_zone(root, zone)
    register, _rdocs, _edoc = facts_mod.load(root)
    governance = govern.load(root)

    # Relationships indexed by endpoint
    incoming: dict[str, list[dict[str, Any]]] = {}
    outgoing: dict[str, list[dict[str, Any]]] = {}
    for rel in sorted(model.relationships.values(), key=lambda r: r.id):
        entry = {
            "id": rel.id,
            "type": rel.type,
            "source": rel.source,
            "target": rel.target,
            "name": rel.name,
            "accessType": rel.access_type,
            "modifier": rel.modifier,
            "isDirected": rel.is_directed,
        }
        outgoing.setdefault(rel.source, []).append(entry)
        incoming.setdefault(rel.target, []).append(entry)

    # Standing decisions & open dispensations indexed by element
    dec_by_el: dict[str, list[dict[str, str]]] = {}
    for dec in sorted(governance.decisions.values(), key=lambda d: d.id):
        if dec.status not in correspond.STANDING_DECISION_STATUSES:
            continue
        rec = {"id": dec.id, "title": dec.title, "status": dec.status, "date": dec.date}
        for ref in dec.related_elements:
            dec_by_el.setdefault(ref, []).append(rec)

    disp_by_el: dict[str, list[dict[str, str]]] = {}
    for disp in sorted(governance.dispensations.values(), key=lambda d: d.id):
        if not disp.is_open(today):
            continue
        rec = {
            "id": disp.id,
            "standard": disp.waives_standard,
            "expires": disp.expires,
            "reason": disp.rationale,
        }
        for ref in disp.applies_to:
            disp_by_el.setdefault(ref, []).append(rec)

    # Exposure paths from public surfaces
    exp_report = security.exposure(root, zone=zone)
    exp_dict = exp_report.as_dict()
    exposed_paths: dict[str, list[str]] = {}
    for surf in exp_report.surfaces:
        ids = [surf.start] + [r.id for r in surf.reached]
        for nid in ids:
            exposed_paths.setdefault(nid, []).extend(ids)
    exposed_paths = {k: sorted(set(v)) for k, v in exposed_paths.items()}

    # Build elements map + deterministic downstream impact sets
    elements_map: dict[str, dict[str, Any]] = {}
    for el in sorted(model.elements.values(), key=lambda e: e.id):
        props = dict(sorted(el.properties.items()))
        mgap = query_mod.field_value(el, "maturityGap")
        if mgap:
            props["maturityGap"] = mgap
        # Compute 3-hop downstream impact set (fast in-memory BFS)
        try:
            imp = impact_mod.analyse(root, scope=el.id, depth=3, today=today, zone=zone)
            impact_ids = sorted({h.element for h in imp.affected})
        except Exception:
            impact_ids = []
        elements_map[el.id] = {
            "id": el.id,
            "type": el.type,
            "layer": oracle.layer_of(el.type) or "Other",
            "name": el.name,
            "owner": el.owner,
            "lastReviewed": el.last_reviewed,
            "documentation": el.documentation,
            "assumed": el.assumed,
            "rationale": el.rationale,
            "standards": list(el.standards),
            "appliesTo": list(el.applies_to),
            "properties": props,
            "provenance": _resolve_provenance(el, register),
            "incoming": incoming.get(el.id, []),
            "outgoing": outgoing.get(el.id, []),
            "decisions": dec_by_el.get(el.id, []),
            "dispensations": disp_by_el.get(el.id, []),
            "impactIds": impact_ids,
            "exposureIds": exposed_paths.get(el.id, []),
        }

    # Render interactive SVGs for every valid view
    view_svgs: dict[str, str] = {}
    views_list: list[dict[str, Any]] = []
    for vid in sorted(model.views):
        v = model.views[vid]
        if any(e not in model.elements for e in v.include):
            continue
        svg_text = render_mod.render_view(model, v, interactive=True)
        view_svgs[vid] = svg_text
        views_list.append(
            {
                "id": v.id,
                "name": v.name,
                "viewpoint": v.viewpoint,
                "documentation": v.documentation,
                "concerns": list(v.concerns),
                "elements": list(v.include),
                "svg": svg_text,
            }
        )

    # Roadmap SVG if any Plateau exists
    roadmap_svg = ""
    if any(e.type == "Plateau" for e in model.elements.values()):
        roadmap_svg = render_mod.render_roadmap_svg(model)

    # Capabilities hierarchy & realizers
    cap_realizers = reports._capability_realizers(model)
    cap_parent: dict[str, str] = {}
    for rel in sorted(model.relationships.values(), key=lambda r: r.id):
        if rel.type in {"Composition", "Aggregation"}:
            src = model.elements.get(rel.source)
            tgt = model.elements.get(rel.target)
            if src and tgt and src.type == "Capability" and tgt.type == "Capability":
                cap_parent[tgt.id] = src.id

    capabilities: list[dict[str, Any]] = []
    for el in sorted(model.elements.values(), key=lambda e: e.id):
        if el.type != "Capability":
            continue
        el_data = elements_map[el.id]
        capabilities.append(
            {
                "id": el.id,
                "name": el.name,
                "parent": cap_parent.get(el.id, ""),
                "owner": el.owner,
                "properties": el_data["properties"],
                "realizers": [a.id for a in cap_realizers.get(el.id, [])],
            }
        )

    applications = [
        {
            "id": el.id,
            "name": el.name,
            "owner": el.owner,
            "timeDisposition": el.properties.get("timeDisposition", "Unclassified"),
            "lifecycle": el.properties.get("lifecycle", ""),
            "functionalFit": el.properties.get("functionalFit", ""),
            "technicalFit": el.properties.get("technicalFit", ""),
            "sixRDisposition": el.properties.get("sixRDisposition", ""),
            "annualRunCost": el.properties.get("annualRunCost", ""),
            "hosting": el.properties.get("hosting", ""),
        }
        for el in sorted(model.elements.values(), key=lambda e: e.id)
        if el.type == "ApplicationComponent"
    ]

    # Reports (always deterministic)
    kpi_data = reports.kpi(root, today=today)
    conf_data = reports.conformance(root, today=today)
    debt_data = reports.debt(root, today=today)
    roadmap_data = reports.roadmap(root, today=today)
    rtm_data = analyst.rtm(root).as_dict()
    glossary_data = analyst.glossary(root).as_dict()
    icd_data = solution.interfaces(root, zone=zone).as_dict()
    crud_data = data_arch.crud_matrix(root, zone=zone).as_dict()

    payload = {
        "meta": {
            "name": model.name or config.get("name") or root.name,
            "zone": zone,
            "asOf": today.isoformat(),
            "lang": lang,
            "toolingVersion": __version__,
        },
        "kpi": kpi_data,
        "conformance": conf_data,
        "debt": debt_data,
        "roadmap": roadmap_data,
        "roadmapSvg": roadmap_svg,
        "rtm": rtm_data,
        "glossary": glossary_data,
        "interfaces": icd_data,
        "crud": crud_data,
        "exposure": exp_dict,
        "elements": elements_map,
        "views": views_list,
        "capabilities": capabilities,
        "applications": applications,
    }
    return payload, view_svgs, roadmap_svg


def _safe_json_for_html(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    # Prevent closing </script> or HTML comment injection inside <script type="application/json">
    return raw.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


_LABELS: dict[str, dict[str, str]] = {
    "en": {
        "subtitle": "Interactive Offline Enterprise Architecture Portal",
        "tab_overview": "Overview",
        "tab_diagrams": "Diagrams",
        "tab_capabilities": "Capability Map",
        "tab_time": "TIME Portfolio",
        "tab_explorer": "Explorer / Query",
        "tab_interfaces": "Interfaces (ICD)",
        "tab_crud": "Data CRUD",
        "tab_rtm": "RTM",
        "tab_roadmap": "Roadmap",
        "tab_debt": "EA Debt",
        "tab_glossary": "Glossary",
        "search_placeholder": "Search by id, name, owner, property...",
        "drawer_empty": "Click any element in a diagram, capability tile, TIME card or table to inspect its evidence, governance, relationships and impact.",
    },
    "pl": {
        "subtitle": "Interaktywny Offline Portal Architektury Korporacyjnej",
        "tab_overview": "Przegląd",
        "tab_diagrams": "Diagramy",
        "tab_capabilities": "Mapa Zdolności",
        "tab_time": "Portfel TIME",
        "tab_explorer": "Eksplorator",
        "tab_interfaces": "Interfejsy (ICD)",
        "tab_crud": "Macierz CRUD",
        "tab_rtm": "Śledzenie RTM",
        "tab_roadmap": "Mapa Drogowa",
        "tab_debt": "Dług EA",
        "tab_glossary": "Słownik",
        "search_placeholder": "Szukaj po id, nazwie, właścicielu, właściwości...",
        "drawer_empty": "Kliknij dowolny element na diagramie, kaflu zdolności, karcie TIME lub w tabeli, aby zobaczyć dowody, governance, relacje i wpływ zmian.",
    },
}


STYLE_CSS = """\
:root {
  --bg: #f8fafc;
  --surface: #ffffff;
  --surface-alt: #f1f5f9;
  --border: #e2e8f0;
  --text: #0f172a;
  --muted: #475569;
  --accent: #2563eb;
  --accent-soft: #dbeafe;
  --danger: #dc2626;
  --warn: #d97706;
  --ok: #16a34a;
  --radius: 8px;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
  background: var(--bg);
  color: var(--text);
  line-height: 1.45;
}
header.topbar {
  background: #0f172a;
  color: #f8fafc;
  padding: 14px 20px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
header.topbar h1 { margin: 0; font-size: 18px; }
header.topbar .meta { font-size: 12px; color: #94a3b8; }
nav.tabs {
  background: var(--surface);
  border-bottom: 1px solid var(--border);
  padding: 0 16px;
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
nav.tabs button {
  background: transparent;
  border: none;
  border-bottom: 2px solid transparent;
  padding: 10px 12px;
  font-size: 13px;
  font-weight: 500;
  color: var(--muted);
  cursor: pointer;
}
nav.tabs button.active {
  color: var(--accent);
  border-bottom-color: var(--accent);
}
.layout {
  display: grid;
  grid-template-columns: 1fr 370px;
  min-height: calc(100vh - 102px);
}
@media (max-width: 1024px) {
  .layout { grid-template-columns: 1fr; }
  aside.drawer { border-left: none; border-top: 1px solid var(--border); }
}
main.content { padding: 18px 20px; overflow-x: auto; }
aside.drawer {
  background: var(--surface);
  border-left: 1px solid var(--border);
  padding: 16px;
  overflow-y: auto;
  max-height: calc(100vh - 102px);
  position: sticky;
  top: 0;
}
.panel { display: none; }
.panel.active { display: block; }
.kpi-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(185px, 1fr));
  gap: 12px;
  margin-bottom: 18px;
}
.card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 14px;
}
.card .label { font-size: 12px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }
.card .val { font-size: 24px; font-weight: 700; margin-top: 4px; }
.card .sub { font-size: 12px; color: var(--muted); margin-top: 2px; }
.toolbar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  margin-bottom: 14px;
}
.toolbar input, .toolbar select, .toolbar button {
  padding: 6px 10px;
  border: 1px solid var(--border);
  border-radius: 6px;
  font-size: 13px;
  background: var(--surface);
  color: var(--text);
}
.toolbar button.primary { background: var(--accent); color: #fff; border-color: var(--accent); cursor: pointer; }
.toolbar button.active-mode { background: #dc2626; color: #fff; border-color: #dc2626; cursor: pointer; }
.svg-stage {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 12px;
  overflow: auto;
}
.svg-stage svg { max-width: 100%; height: auto; display: block; }
.svg-stage .ea-node { cursor: pointer; }
.svg-stage .ea-node:hover rect { stroke: #2563eb; stroke-width: 2.2; }
.svg-stage .ea-node.selected rect { stroke: #2563eb; stroke-width: 3; }
.svg-stage .ea-node.hl-impact rect { stroke: #dc2626; stroke-width: 3; fill: #fee2e2; }
.svg-stage .ea-node.hl-exposure rect { stroke: #d97706; stroke-width: 3; fill: #fef3c7; }
.cap-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(230px, 1fr));
  gap: 12px;
}
.cap-tile {
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 12px;
  cursor: pointer;
  background: var(--surface);
}
.cap-tile h4 { margin: 0 0 6px; font-size: 14px; }
.cap-tile .chips { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 6px; }
.chip {
  display: inline-block;
  padding: 2px 7px;
  border-radius: 999px;
  font-size: 11px;
  background: var(--surface-alt);
  border: 1px solid var(--border);
}
.chip.click { cursor: pointer; }
.chip.click:hover { background: var(--accent-soft); border-color: var(--accent); }
.time-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(240px, 1fr));
  gap: 12px;
}
@media (max-width: 720px) { .time-grid { grid-template-columns: 1fr; } }
.time-quad {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 12px;
}
.time-quad h3 { margin: 0 0 8px; font-size: 15px; display: flex; justify-content: space-between; }
.app-card {
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 8px 10px;
  margin-bottom: 8px;
  cursor: pointer;
  background: var(--bg);
}
.app-card:hover { border-color: var(--accent); background: var(--accent-soft); }
table.data-table {
  width: 100%;
  border-collapse: collapse;
  background: var(--surface);
  border: 1px solid var(--border);
  font-size: 13px;
}
table.data-table th, table.data-table td {
  text-align: left;
  padding: 8px 10px;
  border-bottom: 1px solid var(--border);
  vertical-align: top;
}
table.data-table th { background: var(--surface-alt); font-weight: 600; }
table.data-table tr.clickable { cursor: pointer; }
table.data-table tr.clickable:hover { background: var(--accent-soft); }
.badge { display: inline-block; padding: 1px 6px; border-radius: 4px; font-size: 11px; font-weight: 600; }
.badge-pass { background: #dcfce7; color: #166534; }
.badge-fail { background: #fee2e2; color: #991b1b; }
.badge-gap, .badge-warn { background: #fef3c7; color: #92400e; }
.drawer h2 { margin: 0 0 4px; font-size: 16px; }
.drawer h3 { margin: 14px 0 6px; font-size: 12px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted); }
.drawer .quote {
  border-left: 3px solid var(--accent);
  background: var(--surface-alt);
  padding: 6px 10px;
  margin: 6px 0;
  font-size: 12px;
}
.drawer .kv { width: 100%; font-size: 12px; border-collapse: collapse; }
.drawer .kv td { padding: 3px 4px; border-bottom: 1px solid var(--border); }
.drawer .kv td:first-child { color: var(--muted); width: 42%; }
.drawer .btn-row { display: flex; gap: 6px; flex-wrap: wrap; margin: 10px 0; }
.drawer .btn-row button {
  padding: 5px 8px; font-size: 12px; border-radius: 5px;
  border: 1px solid var(--border); background: var(--surface-alt); cursor: pointer;
}
.drawer .btn-row button.on { background: var(--accent); color: #fff; border-color: var(--accent); }
.muted { color: var(--muted); font-size: 13px; }
"""


APP_JS = """\
(function () {
  "use strict";
  const rawEl = document.getElementById("ea-portal-data");
  const DATA = JSON.parse(rawEl ? rawEl.textContent : "{}");
  const ELEMENTS = DATA.elements || {};
  const VIEWS = DATA.views || [];
  let selectedId = null;
  let highlightMode = null; // null | "impact" | "exposure"

  const PALETTE = [
    "#8dd3c7", "#ffffb3", "#bebada", "#fb8072", "#80b1d3", "#fdb462",
    "#b3de69", "#fccde5", "#d9d9d9", "#bc80bd", "#ccebc5", "#ffed6f"
  ];

  function esc(v) {
    return String(v == null ? "" : v)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  // Tab navigation
  document.querySelectorAll("nav.tabs button").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const target = btn.getAttribute("data-tab");
      document.querySelectorAll("nav.tabs button").forEach(function (b) { b.classList.remove("active"); });
      document.querySelectorAll(".panel").forEach(function (p) { p.classList.remove("active"); });
      btn.classList.add("active");
      const panel = document.getElementById("panel-" + target);
      if (panel) panel.classList.add("active");
    });
  });

  function applySvgHighlights() {
    document.querySelectorAll(".svg-stage .ea-node").forEach(function (node) {
      node.classList.remove("selected", "hl-impact", "hl-exposure");
      const id = node.getAttribute("data-element-id");
      if (id === selectedId) node.classList.add("selected");
      if (selectedId && ELEMENTS[selectedId]) {
        const el = ELEMENTS[selectedId];
        if (highlightMode === "impact" && el.impactIds && el.impactIds.indexOf(id) >= 0) {
          node.classList.add("hl-impact");
        }
        if (highlightMode === "exposure" && el.exposureIds && el.exposureIds.indexOf(id) >= 0) {
          node.classList.add("hl-exposure");
        }
      }
    });
  }

  function selectElement(id) {
    if (!id || !ELEMENTS[id]) return;
    selectedId = id;
    renderDrawer(ELEMENTS[id]);
    applySvgHighlights();
  }

  function renderDrawer(el) {
    const box = document.getElementById("drawer-body");
    if (!box) return;
    let html = "";
    html += "<h2>" + esc(el.name) + "</h2>";
    html += "<div class='muted'><code>" + esc(el.id) + "</code> &middot; " + esc(el.type) + " (" + esc(el.layer) + ")</div>";
    html += "<div class='btn-row'>";
    html += "<button id='btn-hl-impact' class='" + (highlightMode === "impact" ? "on" : "") + "'>Trace Impact (" + (el.impactIds ? el.impactIds.length : 0) + ")</button>";
    html += "<button id='btn-hl-exposure' class='" + (highlightMode === "exposure" ? "on" : "") + "'>Exposure Path (" + (el.exposureIds ? el.exposureIds.length : 0) + ")</button>";
    html += "</div>";
    if (el.documentation) {
      html += "<p style='font-size:13px'>" + esc(el.documentation) + "</p>";
    }
    html += "<h3>Governance & Properties</h3><table class='kv'>";
    html += "<tr><td>Owner</td><td>" + esc(el.owner || "—") + "</td></tr>";
    html += "<tr><td>Last Reviewed</td><td>" + esc(el.lastReviewed || "never") + "</td></tr>";
    if (el.assumed) {
      html += "<tr><td>Assumed</td><td><span class='badge badge-warn'>ASSUMED</span> " + esc(el.rationale) + "</td></tr>";
    }
    Object.keys(el.properties || {}).forEach(function (k) {
      html += "<tr><td>" + esc(k) + "</td><td>" + esc(el.properties[k]) + "</td></tr>";
    });
    if (el.standards && el.standards.length) {
      html += "<tr><td>Standards</td><td>" + esc(el.standards.join(", ")) + "</td></tr>";
    }
    html += "</table>";

    html += "<h3>Provenance & Evidence (" + (el.provenance ? el.provenance.length : 0) + ")</h3>";
    if (!el.provenance || !el.provenance.length) {
      html += "<div class='muted'>No direct quotes recorded.</div>";
    } else {
      el.provenance.forEach(function (p) {
        html += "<div class='quote'>";
        if (p.fact) html += "<div><strong>Fact:</strong> <code>" + esc(p.fact) + "</code></div>";
        if (p.file) html += "<div><strong>Source:</strong> <code>" + esc(p.file) + "</code></div>";
        if (p.quote) html += "<div>&ldquo;" + esc(p.quote) + "&rdquo;</div>";
        html += "</div>";
      });
    }

    if (el.decisions && el.decisions.length) {
      html += "<h3>Standing ADRs (" + el.decisions.length + ")</h3>";
      el.decisions.forEach(function (d) {
        html += "<div class='muted'><code>" + esc(d.id) + "</code> [" + esc(d.status) + "] " + esc(d.title) + "</div>";
      });
    }
    if (el.dispensations && el.dispensations.length) {
      html += "<h3>Open Dispensations (" + el.dispensations.length + ")</h3>";
      el.dispensations.forEach(function (d) {
        html += "<div class='muted'><code>" + esc(d.id) + "</code> (" + esc(d.standard) + ", expires " + esc(d.expires) + ")</div>";
      });
    }

    const rels = (el.outgoing || []).concat(el.incoming || []);
    html += "<h3>Relationships (" + rels.length + ")</h3>";
    if (!rels.length) {
      html += "<div class='muted'>None</div>";
    } else {
      rels.forEach(function (r) {
        const isOut = r.source === el.id;
        const peerId = isOut ? r.target : r.source;
        const peer = ELEMENTS[peerId];
        const arrow = isOut ? "&rarr;" : "&larr;";
        html += "<div style='margin:4px 0;font-size:12px'>";
        html += "<span class='chip'>" + esc(r.type) + (r.accessType ? ":" + esc(r.accessType) : "") + "</span> " + arrow + " ";
        html += "<span class='chip click' data-jump='" + esc(peerId) + "'>" + esc(peer ? peer.name : peerId) + "</span>";
        html += "</div>";
      });
    }

    box.innerHTML = html;
    const btnImp = document.getElementById("btn-hl-impact");
    if (btnImp) btnImp.addEventListener("click", function () {
      highlightMode = highlightMode === "impact" ? null : "impact";
      renderDrawer(el);
      applySvgHighlights();
    });
    const btnExp = document.getElementById("btn-hl-exposure");
    if (btnExp) btnExp.addEventListener("click", function () {
      highlightMode = highlightMode === "exposure" ? null : "exposure";
      renderDrawer(el);
      applySvgHighlights();
    });
    box.querySelectorAll("[data-jump]").forEach(function (chip) {
      chip.addEventListener("click", function () { selectElement(chip.getAttribute("data-jump")); });
    });
  }

  // 1. Overview
  function renderOverview() {
    const kpi = DATA.kpi || {};
    const size = kpi.size || {};
    const ev = kpi.evidence || {};
    const gov = kpi.governance || {};
    const debt = DATA.debt || {};
    const conf = DATA.conformance || {};
    const cards = [
      { l: "Elements", v: size.elements || 0, s: (size.relationships || 0) + " relationships · " + (size.views || 0) + " views" },
      { l: "Evidenced", v: Math.round((ev.evidencedShare || 0) * 100) + "%", s: (ev.assumed || 0) + " assumed · " + (size.facts || 0) + " facts" },
      { l: "Owned", v: Math.round((gov.ownedShare || 0) * 100) + "%", s: Math.round((gov.staleShare || 0) * 100) + "% stale/unreviewed" },
      { l: "EA Debt", v: debt.total || 0, s: (gov.openDispensations || 0) + " open dispensations" },
      { l: "ISO 42010", v: (conf.passed || 0) + " pass", s: (conf.failed || 0) + " fail · " + (conf.gaps || 0) + " gap(s)" }
    ];
    if (kpi.tco) {
      cards.push({
        l: "Annual TCO",
        v: Number(kpi.tco.totalAnnualRunCost).toLocaleString() + " " + kpi.tco.currency,
        s: kpi.tco.pricedElements + " priced · overlap " + Number(kpi.tco.overlappingApplicationsCost).toLocaleString()
      });
    }
    if (kpi.okrs) {
      cards.push({
        l: "OKRs Tracked",
        v: kpi.okrs.total,
        s: kpi.okrs.overdue + " overdue"
      });
    }
    const grid = document.getElementById("overview-kpis");
    if (grid) {
      grid.innerHTML = cards.map(function (c) {
        return "<div class='card'><div class='label'>" + esc(c.l) + "</div><div class='val'>" + esc(c.v) + "</div><div class='sub'>" + esc(c.s) + "</div></div>";
      }).join("");
    }
    const ctable = document.getElementById("overview-conformance");
    if (ctable && conf.items) {
      ctable.innerHTML = "<thead><tr><th>Clause</th><th>Status</th><th>Requirement</th><th>Detail</th></tr></thead><tbody>" +
        conf.items.map(function (i) {
          const cls = i.status === "pass" ? "badge-pass" : (i.status === "fail" ? "badge-fail" : "badge-gap");
          return "<tr><td><strong>" + esc(i.clause) + "</strong></td><td><span class='badge " + cls + "'>" + esc(i.status.toUpperCase()) + "</span></td><td>" + esc(i.requirement) + "</td><td>" + esc(i.detail) + "</td></tr>";
        }).join("") + "</tbody>";
    }
  }

  // 2. Interactive Diagrams
  function renderDiagrams() {
    const sel = document.getElementById("view-select");
    const stage = document.getElementById("diagram-stage");
    const meta = document.getElementById("diagram-meta");
    if (!sel || !stage) return;
    if (!VIEWS.length) {
      stage.innerHTML = "<div class='muted'>No views defined in this model.</div>";
      return;
    }
    sel.innerHTML = VIEWS.map(function (v, idx) {
      return "<option value='" + idx + "'>" + esc(v.name) + " (" + esc(v.id) + ")</option>";
    }).join("");
    function show(idx) {
      const v = VIEWS[idx];
      if (!v) return;
      meta.textContent = (v.viewpoint ? "Viewpoint: " + v.viewpoint + " · " : "") + (v.documentation || "");
      stage.innerHTML = v.svg;
      stage.querySelectorAll(".ea-node").forEach(function (node) {
        node.addEventListener("click", function () {
          selectElement(node.getAttribute("data-element-id"));
        });
      });
      applySvgHighlights();
    }
    sel.addEventListener("change", function () { show(Number(sel.value)); });
    show(0);
  }

  // 3. Capability Map + Heatmap switcher
  function renderCapabilities() {
    const caps = DATA.capabilities || [];
    const sel = document.getElementById("cap-heatmap");
    const box = document.getElementById("cap-grid");
    const legend = document.getElementById("cap-legend");
    if (!box) return;
    if (!caps.length) {
      box.innerHTML = "<div class='muted'>No Capabilities in this model.</div>";
      return;
    }
    function draw() {
      const key = sel ? sel.value : "assessment";
      const vals = [];
      caps.forEach(function (c) {
        const val = key === "owner" ? (c.owner || "") : ((c.properties || {})[key] || "");
        if (val && vals.indexOf(val) < 0) vals.push(val);
      });
      vals.sort();
      const colours = {};
      vals.forEach(function (v, idx) { colours[v] = PALETTE[idx % PALETTE.length]; });
      if (legend) {
        legend.innerHTML = vals.map(function (v) {
          return "<span class='chip' style='background:" + colours[v] + "'>" + esc(v) + "</span>";
        }).join(" ") + " <span class='chip' style='background:#fff'>unset</span>";
      }
      box.innerHTML = caps.map(function (c) {
        const val = key === "owner" ? (c.owner || "") : ((c.properties || {})[key] || "");
        const bg = val ? colours[val] : "#ffffff";
        const apps = (c.realizers || []).map(function (aid) {
          const a = ELEMENTS[aid];
          return "<span class='chip click' data-jump='" + esc(aid) + "'>" + esc(a ? a.name : aid) + "</span>";
        }).join("");
        return "<div class='cap-tile' style='background:" + bg + "' data-cap='" + esc(c.id) + "'>" +
          "<h4>" + esc(c.name) + "</h4>" +
          "<div class='muted'>" + esc(key) + ": <strong>" + esc(val || "—") + "</strong></div>" +
          "<div class='chips'>" + (apps || "<span class='muted'>No realizers</span>") + "</div></div>";
      }).join("");
      box.querySelectorAll(".cap-tile").forEach(function (tile) {
        tile.addEventListener("click", function (ev) {
          const chip = ev.target.closest("[data-jump]");
          if (chip) { ev.stopPropagation(); selectElement(chip.getAttribute("data-jump")); return; }
          selectElement(tile.getAttribute("data-cap"));
        });
      });
    }
    if (sel) sel.addEventListener("change", draw);
    draw();
  }

  // 4. TIME 2x2 Matrix
  function renderTime() {
    const box = document.getElementById("time-grid");
    if (!box) return;
    const apps = DATA.applications || [];
    const quads = ["Invest", "Migrate", "Tolerate", "Eliminate", "Unclassified"];
    box.innerHTML = quads.map(function (q) {
      const list = apps.filter(function (a) { return (a.timeDisposition || "Unclassified") === q; });
      if (q === "Unclassified" && !list.length) return "";
      return "<div class='time-quad'><h3><span>" + esc(q) + "</span><span class='chip'>" + list.length + "</span></h3>" +
        (list.map(function (a) {
          const meta = [a.lifecycle, a.sixRDisposition, a.annualRunCost ? "cost " + a.annualRunCost : ""].filter(Boolean).join(" · ");
          return "<div class='app-card' data-app='" + esc(a.id) + "'><strong>" + esc(a.name) + "</strong><div class='muted'>" + esc(meta || a.owner || a.id) + "</div></div>";
        }).join("") || "<div class='muted'>None</div>") + "</div>";
    }).join("");
    box.querySelectorAll(".app-card").forEach(function (card) {
      card.addEventListener("click", function () { selectElement(card.getAttribute("data-app")); });
    });
  }

  // 5. Explorer / Faceted Search
  function renderExplorer() {
    const qInput = document.getElementById("exp-search");
    const layerSel = document.getElementById("exp-layer");
    const typeSel = document.getElementById("exp-type");
    const tbody = document.getElementById("exp-tbody");
    const countEl = document.getElementById("exp-count");
    if (!tbody) return;
    const all = Object.values(ELEMENTS);
    const layers = Array.from(new Set(all.map(function (e) { return e.layer; }))).sort();
    const types = Array.from(new Set(all.map(function (e) { return e.type; }))).sort();
    if (layerSel) layerSel.innerHTML = "<option value=''>All layers</option>" + layers.map(function (l) { return "<option>" + esc(l) + "</option>"; }).join("");
    if (typeSel) typeSel.innerHTML = "<option value=''>All types</option>" + types.map(function (t) { return "<option>" + esc(t) + "</option>"; }).join("");

    function draw() {
      const term = (qInput ? qInput.value : "").trim().toLowerCase();
      const layer = layerSel ? layerSel.value : "";
      const type = typeSel ? typeSel.value : "";
      const filtered = all.filter(function (e) {
        if (layer && e.layer !== layer) return false;
        if (type && e.type !== type) return false;
        if (!term) return true;
        const hay = (e.id + " " + e.name + " " + e.type + " " + e.owner + " " + JSON.stringify(e.properties)).toLowerCase();
        return hay.indexOf(term) >= 0;
      });
      if (countEl) countEl.textContent = filtered.length + " / " + all.length + " elements";
      tbody.innerHTML = filtered.map(function (e) {
        return "<tr class='clickable' data-el='" + esc(e.id) + "'><td><code>" + esc(e.id) + "</code></td><td>" + esc(e.name) + "</td><td>" + esc(e.type) + "</td><td>" + esc(e.layer) + "</td><td>" + esc(e.owner || "—") + "</td></tr>";
      }).join("");
      tbody.querySelectorAll("tr[data-el]").forEach(function (tr) {
        tr.addEventListener("click", function () { selectElement(tr.getAttribute("data-el")); });
      });
    }
    [qInput, layerSel, typeSel].forEach(function (el) { if (el) el.addEventListener("input", draw); });
    draw();
  }

  // 6. Tables (Interfaces, CRUD, RTM, Roadmap, Debt, Glossary)
  function renderTables() {
    const icdBody = document.getElementById("icd-tbody");
    if (icdBody) {
      const rows = (DATA.interfaces && DATA.interfaces.rows) || [];
      icdBody.innerHTML = rows.map(function (r) {
        return "<tr class='clickable' data-el='" + esc(r.source) + "'><td><code>" + esc(r.id) + "</code></td><td>" + esc(r.sourceName) + "</td><td>" + esc(r.targetName) + "</td><td>" + esc(r.pattern) + "</td><td>" + esc(r.trustCrossing || "—") + "</td><td>" + esc(r.sla || "—") + "</td></tr>";
      }).join("") || "<tr><td colspan='6' class='muted'>No integrations</td></tr>";
    }
    const crudBody = document.getElementById("crud-tbody");
    if (crudBody) {
      const objs = (DATA.crud && DATA.crud.dataObjects) || [];
      crudBody.innerHTML = objs.map(function (o) {
        const flags = [];
        if (o.splitBrain) flags.push("<span class='badge badge-fail'>split-brain</span>");
        if (o.unwritten) flags.push("<span class='badge badge-warn'>unwritten</span>");
        return "<tr class='clickable' data-el='" + esc(o.id) + "'><td><code>" + esc(o.id) + "</code></td><td>" + esc(o.name) + "</td><td>" + esc(o.systemOfRecord || "—") + "</td><td>" + esc((o.writers || []).join(", ") || "—") + "</td><td>" + esc((o.readers || []).join(", ") || "—") + "</td><td>" + (flags.join(" ") || "<span class='badge badge-pass'>ok</span>") + "</td></tr>";
      }).join("") || "<tr><td colspan='6' class='muted'>No DataObjects</td></tr>";
    }
    const rtmBody = document.getElementById("rtm-tbody");
    if (rtmBody) {
      const rows = (DATA.rtm && DATA.rtm.rows) || [];
      rtmBody.innerHTML = rows.map(function (r) {
        return "<tr class='clickable' data-el='" + esc(r.id) + "'><td><code>" + esc(r.id) + "</code></td><td>" + esc(r.name) + "</td><td>" + esc((r.appliesTo || []).join(", ") || "—") + "</td><td>" + esc((r.inheritedBy || []).join(", ") || "—") + "</td><td>" + esc((r.realizedBy || []).join(", ") || "—") + "</td></tr>";
      }).join("") || "<tr><td colspan='5' class='muted'>No motivation obligations</td></tr>";
    }
    const rmStage = document.getElementById("roadmap-stage");
    if (rmStage) {
      rmStage.innerHTML = DATA.roadmapSvg || "<div class='muted'>No plateaus defined.</div>";
    }
    const debtBody = document.getElementById("debt-tbody");
    if (debtBody) {
      const items = (DATA.debt && DATA.debt.items) || [];
      debtBody.innerHTML = items.map(function (d) {
        return "<tr class='clickable' data-el='" + esc(d.concept) + "'><td><span class='badge badge-warn'>" + esc(d.kind) + "</span></td><td><code>" + esc(d.concept) + "</code></td><td>" + esc(d.detail) + "</td></tr>";
      }).join("") || "<tr><td colspan='3' class='muted'>No EA debt items</td></tr>";
    }
    const glosBody = document.getElementById("glossary-tbody");
    if (glosBody) {
      const rows = (DATA.glossary && DATA.glossary.entries) || [];
      glosBody.innerHTML = rows.map(function (g) {
        return "<tr><td><code>" + esc(g.id) + "</code></td><td><strong>" + esc(g.name) + "</strong></td><td>" + esc((g.aliases || []).join(", ") || "—") + "</td><td>" + esc(g.kind || "—") + "</td></tr>";
      }).join("") || "<tr><td colspan='4' class='muted'>No glossary entities</td></tr>";
    }
    document.querySelectorAll("table.data-table tr[data-el]").forEach(function (tr) {
      tr.addEventListener("click", function () { selectElement(tr.getAttribute("data-el")); });
    });
  }

  renderOverview();
  renderDiagrams();
  renderCapabilities();
  renderTime();
  renderExplorer();
  renderTables();
})();
"""


def _render_index_html(payload: dict[str, Any], lang: str) -> str:
    t = _LABELS.get(lang, _LABELS["en"])
    meta = payload["meta"]
    safe_name = html.escape(str(meta["name"]))
    title = f"{safe_name} — {html.escape(t['subtitle'])}"
    embedded = _safe_json_for_html(payload)
    return f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title}</title>
  <link rel="stylesheet" href="style.css">
</head>
<body>
  <header class="topbar">
    <div>
      <h1>{safe_name}</h1>
      <div class="meta">{t['subtitle']}</div>
    </div>
    <div class="meta">Zone: <strong>{html.escape(str(meta['zone']))}</strong> &middot; As of: <strong>{html.escape(str(meta['asOf']))}</strong> &middot; ea-skills {html.escape(str(meta['toolingVersion']))}</div>
  </header>
  <nav class="tabs" role="tablist">
    <button class="active" data-tab="overview">{t['tab_overview']}</button>
    <button data-tab="diagrams">{t['tab_diagrams']}</button>
    <button data-tab="capabilities">{t['tab_capabilities']}</button>
    <button data-tab="time">{t['tab_time']}</button>
    <button data-tab="explorer">{t['tab_explorer']}</button>
    <button data-tab="interfaces">{t['tab_interfaces']}</button>
    <button data-tab="crud">{t['tab_crud']}</button>
    <button data-tab="rtm">{t['tab_rtm']}</button>
    <button data-tab="roadmap">{t['tab_roadmap']}</button>
    <button data-tab="debt">{t['tab_debt']}</button>
    <button data-tab="glossary">{t['tab_glossary']}</button>
  </nav>
  <div class="layout">
    <main class="content">
      <section id="panel-overview" class="panel active">
        <div id="overview-kpis" class="kpi-grid"></div>
        <h3>ISO/IEC/IEEE 42010:2022 Clause 6</h3>
        <table id="overview-conformance" class="data-table"></table>
      </section>
      <section id="panel-diagrams" class="panel">
        <div class="toolbar">
          <select id="view-select"></select>
          <span id="diagram-meta" class="muted"></span>
        </div>
        <div id="diagram-stage" class="svg-stage"></div>
      </section>
      <section id="panel-capabilities" class="panel">
        <div class="toolbar">
          <label for="cap-heatmap">Heatmap:</label>
          <select id="cap-heatmap">
            <option value="assessment">assessment</option>
            <option value="maturityGap">maturityGap</option>
            <option value="capabilityMaturity">capabilityMaturity</option>
            <option value="strategicImportance">strategicImportance</option>
            <option value="doraCriticality">doraCriticality</option>
            <option value="owner">owner</option>
          </select>
          <div id="cap-legend"></div>
        </div>
        <div id="cap-grid" class="cap-grid"></div>
      </section>
      <section id="panel-time" class="panel">
        <div id="time-grid" class="time-grid"></div>
      </section>
      <section id="panel-explorer" class="panel">
        <div class="toolbar">
          <input id="exp-search" type="search" placeholder="{t['search_placeholder']}" style="min-width:260px">
          <select id="exp-layer"></select>
          <select id="exp-type"></select>
          <span id="exp-count" class="muted"></span>
        </div>
        <table class="data-table">
          <thead><tr><th>ID</th><th>Name</th><th>Type</th><th>Layer</th><th>Owner</th></tr></thead>
          <tbody id="exp-tbody"></tbody>
        </table>
      </section>
      <section id="panel-interfaces" class="panel">
        <table class="data-table">
          <thead><tr><th>ID</th><th>Source</th><th>Target</th><th>Pattern</th><th>Trust Crossing</th><th>SLA</th></tr></thead>
          <tbody id="icd-tbody"></tbody>
        </table>
      </section>
      <section id="panel-crud" class="panel">
        <table class="data-table">
          <thead><tr><th>ID</th><th>Data Object</th><th>System of Record</th><th>Writers</th><th>Readers</th><th>Status</th></tr></thead>
          <tbody id="crud-tbody"></tbody>
        </table>
      </section>
      <section id="panel-rtm" class="panel">
        <table class="data-table">
          <thead><tr><th>ID</th><th>Obligation</th><th>Applies To</th><th>Inherited By (SBB)</th><th>Realized By</th></tr></thead>
          <tbody id="rtm-tbody"></tbody>
        </table>
      </section>
      <section id="panel-roadmap" class="panel">
        <div id="roadmap-stage" class="svg-stage"></div>
      </section>
      <section id="panel-debt" class="panel">
        <table class="data-table">
          <thead><tr><th>Kind</th><th>Concept</th><th>Detail</th></tr></thead>
          <tbody id="debt-tbody"></tbody>
        </table>
      </section>
      <section id="panel-glossary" class="panel">
        <table class="data-table">
          <thead><tr><th>ID</th><th>Name</th><th>Aliases</th><th>Kind</th></tr></thead>
          <tbody id="glossary-tbody"></tbody>
        </table>
      </section>
    </main>
    <aside class="drawer">
      <div id="drawer-body"><p class="muted">{t['drawer_empty']}</p></div>
    </aside>
  </div>
  <script id="ea-portal-data" type="application/json">{embedded}</script>
  <script src="app.js"></script>
</body>
</html>
"""


def build(
    root: Path,
    zone: str = "approved",
    out_dir: Path | None = None,
    today: date | None = None,
    lang: str = i18n.DEFAULT,
) -> PortalBuildResult:
    """Generate the offline static HTML portal bundle."""
    today = today or date.today()
    target_dir = (out_dir or (root / "build" / "portal")).resolve()
    payload, view_svgs, roadmap_svg = _build_payload(root, zone=zone, today=today, lang=lang)

    target_dir.mkdir(parents=True, exist_ok=True)
    views_dir = target_dir / "views"
    views_dir.mkdir(parents=True, exist_ok=True)

    written: list[Path] = []
    index_path = target_dir / "index.html"
    index_path.write_text(_render_index_html(payload, lang=lang), encoding="utf-8", newline="\n")
    written.append(index_path)

    css_path = target_dir / "style.css"
    css_path.write_text(STYLE_CSS, encoding="utf-8", newline="\n")
    written.append(css_path)

    js_path = target_dir / "app.js"
    js_path.write_text(APP_JS, encoding="utf-8", newline="\n")
    written.append(js_path)

    data_path = target_dir / "data.json"
    data_path.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    written.append(data_path)

    for vid in sorted(view_svgs):
        svg_path = views_dir / f"{vid}.svg"
        svg_path.write_text(view_svgs[vid], encoding="utf-8", newline="\n")
        written.append(svg_path)

    if roadmap_svg:
        rm_path = views_dir / "roadmap.svg"
        rm_path.write_text(roadmap_svg, encoding="utf-8", newline="\n")
        written.append(rm_path)

    return PortalBuildResult(
        out_dir=target_dir,
        zone=zone,
        as_of=today.isoformat(),
        lang=lang,
        files=written,
        elements=len(payload["elements"]),
        views=len(payload["views"]),
    )
