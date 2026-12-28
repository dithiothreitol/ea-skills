"""Tests for Phase 10C: interactive offline HTML portal, BPMN 2.0 XML intake (+ --stage),
organisational ownership catalog (org/teams.yaml + GOV006), and Goal/Outcome OKR tracking.
"""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from easkills import bpmn, cli, genschema, org, portal, reports, validate

REPO_ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = REPO_ROOT / "eval" / "example"
TODAY = date(2026, 7, 30)

SAMPLE_BPMN = """\
<?xml version="1.0" encoding="UTF-8"?>
<definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL" id="defs-order" targetNamespace="http://example.test/bpmn">
  <collaboration id="collab-1">
    <participant id="part-ops" name="Order Operations" processRef="proc-fulfil"/>
    <participant id="part-carrier" name="External Carrier"/>
    <messageFlow id="mf-1" name="Dispatch Notice" sourceRef="task-ship" targetRef="part-carrier"/>
  </collaboration>
  <process id="proc-fulfil" name="Order Fulfilment" isExecutable="false">
    <laneSet id="ls-1">
      <lane id="lane-cs" name="Customer Service">
        <flowNodeRef>evt-start</flowNodeRef>
        <flowNodeRef>task-check</flowNodeRef>
      </lane>
      <lane id="lane-wh" name="Warehouse Team">
        <flowNodeRef>task-ship</flowNodeRef>
        <flowNodeRef>evt-end</flowNodeRef>
      </lane>
    </laneSet>
    <startEvent id="evt-start" name="Order Received"/>
    <userTask id="task-check" name="Validate Order"/>
    <exclusiveGateway id="gw-stock" name="In Stock?"/>
    <serviceTask id="task-ship" name="Ship Parcel"/>
    <endEvent id="evt-end" name="Order Shipped"/>
    <sequenceFlow id="sf-1" sourceRef="evt-start" targetRef="task-check"/>
    <sequenceFlow id="sf-2" sourceRef="task-check" targetRef="gw-stock"/>
    <sequenceFlow id="sf-3" name="Yes" sourceRef="gw-stock" targetRef="task-ship">
      <conditionExpression>inStock == true</conditionExpression>
    </sequenceFlow>
    <sequenceFlow id="sf-4" sourceRef="task-ship" targetRef="evt-end"/>
  </process>
</definitions>
"""


def _make_repo(tmp_path: Path, name: str = "repo") -> Path:
    root = tmp_path / name
    (root / "model" / "approved").mkdir(parents=True)
    (root / "model" / "staging").mkdir(parents=True)
    (root / "facts" / "sources").mkdir(parents=True)
    (root / "facts" / "register").mkdir(parents=True)
    (root / "standards").mkdir(parents=True)
    (root / "governance-log" / "decisions").mkdir(parents=True)
    (root / "governance-log" / "dispensations").mkdir(parents=True)
    (root / "governance-log" / "requests").mkdir(parents=True)
    (root / "ea.config.yaml").write_text("name: Phase 10C Test\nstalenessDays: 365\n", encoding="utf-8")
    return root


# ------------------------------------------------------------------ Interactive Portal


def test_portal_builds_deterministic_zero_cdn_bundle_on_example(tmp_path: Path) -> None:
    out_a = tmp_path / "portal-a"
    out_b = tmp_path / "portal-b"

    res_a = portal.build(EXAMPLE, zone="approved", out_dir=out_a, today=TODAY, lang="en")
    res_b = portal.build(EXAMPLE, zone="approved", out_dir=out_b, today=TODAY, lang="en")

    assert res_a.elements == 20
    assert res_a.views == 4
    for rel in ("index.html", "style.css", "app.js", "data.json"):
        assert (out_a / rel).is_file()
        assert (out_a / rel).read_bytes() == (out_b / rel).read_bytes(), f"{rel} must be byte-stable"

    html_text = (out_a / "index.html").read_text(encoding="utf-8")
    css_text = (out_a / "style.css").read_text(encoding="utf-8")
    js_text = (out_a / "app.js").read_text(encoding="utf-8")
    # Zero external CDN links or remote asset fetches
    for text in (html_text, css_text, js_text):
        assert not re.search(r'(?:src|href)\s*=\s*["\']https?://', text, re.IGNORECASE)
        assert not re.search(r'@import\s+|url\(\s*["\']?https?://', text, re.IGNORECASE)

    # Embedded JSON payload parses cleanly and matches data.json
    match = re.search(r'<script id="ea-portal-data" type="application/json">(.*?)</script>', html_text, re.DOTALL)
    assert match is not None
    embedded = json.loads(match.group(1))
    disk = json.loads((out_a / "data.json").read_text(encoding="utf-8"))
    assert embedded == disk
    assert "app-erp-core" in embedded["elements"]
    assert embedded["elements"]["app-erp-core"]["provenance"]

    # Interactive SVG nodes carry class='ea-node' and data-element-id hooks
    view_svg = (out_a / "views" / "layered-overview.svg").read_text(encoding="utf-8")
    assert "class='ea-node'" in view_svg
    assert "data-element-id='app-erp-core'" in view_svg

    # Polish UI + CLI smoke test
    out_pl = tmp_path / "portal-pl"
    json_out = tmp_path / "portal-report.json"
    rc = cli.main(
        [
            "portal",
            "--root",
            str(EXAMPLE),
            "--out",
            str(out_pl),
            "--as-of",
            TODAY.isoformat(),
            "--lang",
            "pl",
            "--json",
            str(json_out),
        ]
    )
    assert rc == 0
    assert "Mapa Zdolności" in (out_pl / "index.html").read_text(encoding="utf-8")
    assert json.loads(json_out.read_text(encoding="utf-8"))["lang"] == "pl"


def test_portal_escapes_script_tags_and_renders_roadmap_and_okrs(tmp_path: Path) -> None:
    root = _make_repo(tmp_path, "xss")
    (root / "ea.config.yaml").write_text(
        "name: \"Evil </script><img src=x onerror=alert(1)>\"\n", encoding="utf-8"
    )
    (root / "model" / "approved" / "core.yaml").write_text(
        "elements:\n"
        "  - id: goal-latency\n"
        "    type: Goal\n"
        "    name: Cut checkout latency\n"
        "    owner: ea-team\n"
        "    lastReviewed: '2026-07-01'\n"
        "    assumed: true\n"
        "    rationale: test OKR\n"
        "    properties:\n"
        "      targetValue: '200'\n"
        "      currentValue: '450'\n"
        "      kpiUnit: ms\n"
        "      targetDate: '2026-06-01'\n"
        "  - id: plt-2027\n"
        "    type: Plateau\n"
        "    name: Target 2027\n"
        "    owner: ea-team\n"
        "    lastReviewed: '2026-07-01'\n"
        "    assumed: true\n"
        "    rationale: test plateau\n"
        "    properties:\n"
        "      plateauDate: '2027-01-01'\n",
        encoding="utf-8",
    )
    out = tmp_path / "portal-xss"
    res = portal.build(root, out_dir=out, today=TODAY)
    assert (out / "views" / "roadmap.svg").is_file()
    html_text = (out / "index.html").read_text(encoding="utf-8")
    assert "<img src=x" not in html_text
    assert html_text.count("</script>") == 2  # only the data script + app.js script
    data = json.loads((out / "data.json").read_text(encoding="utf-8"))
    assert data["kpi"]["okrs"]["total"] == 1
    assert data["kpi"]["okrs"]["overdue"] == 1
    assert any(p.name == "roadmap.svg" for p in res.files)


# ------------------------------------------------------------------ BPMN 2.0 XML Intake


def test_intake_bpmn_generates_citable_source_and_valid_staging_proposal(tmp_path: Path) -> None:
    root = _make_repo(tmp_path, "bpmn-repo")
    src = tmp_path / "order-fulfilment.bpmn"
    src.write_text(SAMPLE_BPMN, encoding="utf-8")

    json_out = tmp_path / "bpmn-report.json"
    rc = cli.main(["intake-bpmn", "--root", str(root), "--file", str(src), "--stage", "--json", str(json_out)])
    assert rc == 0

    meta = json.loads(json_out.read_text(encoding="utf-8"))
    assert meta["counts"]["processes"] == 1
    assert meta["counts"]["participants"] == 2
    assert meta["counts"]["lanes"] == 2
    assert meta["counts"]["tasks"] == 2
    assert meta["counts"]["events"] == 2
    assert meta["counts"]["gateways"] == 1
    assert meta["counts"]["sequenceFlows"] == 4
    assert meta["counts"]["messageFlows"] == 1

    md_path = root / "facts" / "sources" / "order-fulfilment.md"
    assert md_path.is_file()
    md_text = md_path.read_text(encoding="utf-8")
    assert "SHA-256" in md_text
    assert "Customer Service" in md_text
    assert "Validate Order" in md_text
    assert "Dispatch Notice" in md_text

    stage_path = root / "model" / "staging" / "proposed-bpmn-order-fulfilment.yaml"
    assert stage_path.is_file()
    stage_text = stage_path.read_text(encoding="utf-8")
    # Gateway collapsed: task-check triggers task-ship directly
    assert "type: BusinessRole" in stage_text
    assert "type: BusinessActor" in stage_text
    assert "type: BusinessProcess" in stage_text
    assert "type: BusinessEvent" in stage_text
    assert "type: Assignment" in stage_text
    assert "type: Triggering" in stage_text

    # Staged proposal passes validate --zone staging with zero errors (quotes match verbatim!)
    val = validate.validate(root, zone="staging", today=TODAY)
    assert val.ok, val.render()

    # Refuses overwrite without --overwrite
    with pytest.raises(bpmn.BpmnError, match="already exists"):
        bpmn.intake_bpmn(root, src, stage=True, overwrite=False)

    # Rejects path escaping repository root
    with pytest.raises(bpmn.BpmnError, match="outside repository root"):
        bpmn.intake_bpmn(root, src, out=tmp_path / "escape.md")


# ------------------------------------------------------------------ Org Catalog & GOV006


def test_org_catalog_validates_owners_and_emits_gov006(tmp_path: Path) -> None:
    root = _make_repo(tmp_path, "org-repo")
    (root / "model" / "approved" / "core.yaml").write_text(
        "elements:\n"
        "  - id: app-good\n"
        "    type: ApplicationComponent\n"
        "    name: Core Billing\n"
        "    owner: Billing Squad\n"
        "    lastReviewed: '2026-07-01'\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "    properties:\n"
        "      businessOwner: billing-ops\n"
        "      technicalOwner: billing@example.test\n"
        "      dataSteward: team-billing\n"
        "  - id: app-unknown\n"
        "    type: ApplicationComponent\n"
        "    name: Ghost Service\n"
        "    owner: mystery-team@example.test\n"
        "    lastReviewed: '2026-07-01'\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "    properties:\n"
        "      dataSteward: rogue-steward\n",
        encoding="utf-8",
    )

    # Without org/teams.yaml: GOV006 stays completely silent
    val_no_org = validate.validate(root, zone="approved", today=TODAY)
    assert "GOV006" not in {f.code for f in val_no_org.findings}

    # With org/teams.yaml: known id/name/email/alias pass; unknown owner & dataSteward fire GOV006
    (root / "org").mkdir()
    (root / "org" / "teams.yaml").write_text(
        "teams:\n"
        "  - id: team-billing\n"
        "    name: Billing Squad\n"
        "    email: billing@example.test\n"
        "    lead: Jane Doe\n"
        "    domain: Finance\n"
        "    aliases:\n"
        "      - billing-ops\n",
        encoding="utf-8",
    )
    catalog = org.load(root)
    assert catalog.exists and not catalog.schema_errors and not catalog.parse_error
    assert catalog.matches("team-billing")
    assert catalog.matches("billing squad")
    assert catalog.matches("BILLING@EXAMPLE.TEST")
    assert catalog.matches("billing-ops")
    assert not catalog.matches("mystery-team@example.test")

    val_with_org = validate.validate(root, zone="approved", today=TODAY)
    gov006 = [f for f in val_with_org.warnings if f.code == "GOV006"]
    assert len(gov006) == 2
    assert all(f.concept == "app-unknown" for f in gov006)
    assert any("owner 'mystery-team@example.test'" in f.message for f in gov006)
    assert any("dataSteward 'rogue-steward'" in f.message for f in gov006)

    # Schema-invalid org/teams.yaml surfaces as SCHEMA001 error
    (root / "org" / "teams.yaml").write_text("teams:\n  - id: BAD ID\n", encoding="utf-8")
    val_bad_org = validate.validate(root, zone="approved", today=TODAY)
    assert not val_bad_org.ok
    assert any(f.code == "SCHEMA001" and f.file == "org/teams.yaml" for f in val_bad_org.errors)


# ------------------------------------------------------------------ OKR Tracking


def test_okr_kpi_opt_in_and_metrics_schema_valid(tmp_path: Path) -> None:
    # Opt-in parity: example repo has no OKR properties, so no 'okrs' key
    ex_kpi = reports.kpi(EXAMPLE, today=TODAY)
    assert "okrs" not in ex_kpi

    root = _make_repo(tmp_path, "okr-repo")
    (root / "model" / "approved" / "strategy.yaml").write_text(
        "elements:\n"
        "  - id: goal-uptime\n"
        "    type: Goal\n"
        "    name: Maintain 99.95% checkout uptime\n"
        "    owner: sre@example.test\n"
        "    lastReviewed: '2026-07-01'\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "    properties:\n"
        "      targetValue: '99.95'\n"
        "      currentValue: '99.91'\n"
        "      kpiUnit: '%'\n"
        "      targetDate: '2026-12-31'\n"
        "  - id: out-leadtime\n"
        "    type: Outcome\n"
        "    name: Reduce order lead time\n"
        "    owner: ops@example.test\n"
        "    lastReviewed: '2026-07-01'\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "    properties:\n"
        "      targetValue: '2'\n"
        "      currentValue: '5'\n"
        "      kpiUnit: days\n"
        "      targetDate: '2026-05-01'\n",
        encoding="utf-8",
    )
    val = validate.validate(root, zone="approved", today=TODAY)
    assert val.ok, val.render()

    kpi_data = reports.kpi(root, today=TODAY)
    assert "okrs" in kpi_data
    assert kpi_data["okrs"]["total"] == 2
    assert kpi_data["okrs"]["overdue"] == 1
    assert "OKRs" in reports.render_kpi(kpi_data)
    assert "2 tracked (1 overdue)" in reports.render_kpi(kpi_data)

    # Validates against metrics.schema.json
    validator = Draft202012Validator(genschema.load_metrics_schema())
    errors = list(validator.iter_errors(kpi_data))
    assert not errors, errors
