"""Tests for Phase 10B: Roadmap overrides & SVG, ARB/HLD pack, ABB->SBB inheritance,
APM enums & TCO rollup, ICD interfaces, OpenAPI/AsyncAPI intake/check, and Shadow IT delta."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

from easkills import (
    analyst,
    check as check_mod,
    cli,
    contextpack,
    diff as diff_mod,
    docgen,
    dsl,
    render as render_mod,
    reports,
    serve as serve_mod,
    solution,
    validate,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = REPO_ROOT / "eval" / "example"


def _write_minimal_repo(tmp_path: Path) -> Path:
    root = tmp_path / "mini"
    (root / "model" / "approved").mkdir(parents=True)
    (root / "model" / "staging").mkdir(parents=True)
    (root / "facts" / "sources").mkdir(parents=True)
    (root / "standards").mkdir(parents=True)
    (root / "governance-log" / "decisions").mkdir(parents=True)
    (root / "governance-log" / "dispensations").mkdir(parents=True)
    (root / "governance-log" / "requests").mkdir(parents=True)
    (root / "ea.config.yaml").write_text(
        "name: Mini EA\n"
        "stalenessDays: 365\n"
        "costModel:\n"
        "  currency: EUR\n",
        encoding="utf-8",
    )
    (root / "facts" / "sources" / "brief.md").write_text(
        "# Brief\n\n"
        "Orders Service and Billing App both write directly to the shared Orders DB.\n"
        "Cloud IAM Pattern requires MFA for all concrete identity solutions.\n"
        "Orders Service migrates from active to phase-out in Target Plateau.\n"
        "Legacy ERP is marked Eliminate while still rated excellent functional fit.\n"
        "Annual run cost is 120000 EUR for Orders Service and 80000 EUR for Billing App.\n",
        encoding="utf-8",
    )
    (root / "facts" / "entities.yaml").write_text(
        "entities:\n"
        "  - id: ent-orders\n"
        "    name: Orders Service\n"
        "    kind: application\n"
        "    aliases:\n"
        "      - OrderHub SaaS\n",
        encoding="utf-8",
    )
    (root / "model" / "approved" / "core.yaml").write_text(
        "elements:\n"
        "  - id: cap-ordering\n"
        "    type: Capability\n"
        "    name: Order Management\n"
        "    owner: ea-team\n"
        "    lastReviewed: '2026-06-01'\n"
        "    provenance:\n"
        "      - file: facts/sources/brief.md\n"
        "        quote: Orders Service and Billing App both write directly to the shared Orders DB.\n"
        "  - id: abb-iam\n"
        "    type: ApplicationComponent\n"
        "    name: Cloud IAM Building Block\n"
        "    owner: sec-team\n"
        "    lastReviewed: '2026-06-01'\n"
        "    properties:\n"
        "      buildingBlock: ABB\n"
        "    provenance:\n"
        "      - file: facts/sources/brief.md\n"
        "        quote: Cloud IAM Pattern requires MFA for all concrete identity solutions.\n"
        "  - id: req-mfa\n"
        "    type: Requirement\n"
        "    name: Require MFA on identity solutions\n"
        "    owner: sec-team\n"
        "    lastReviewed: '2026-06-01'\n"
        "    appliesTo:\n"
        "      - abb-iam\n"
        "    provenance:\n"
        "      - file: facts/sources/brief.md\n"
        "        quote: Cloud IAM Pattern requires MFA for all concrete identity solutions.\n"
        "  - id: app-orders\n"
        "    type: ApplicationComponent\n"
        "    name: Orders Service\n"
        "    owner: order-team\n"
        "    lastReviewed: '2026-06-01'\n"
        "    properties:\n"
        "      buildingBlock: SBB\n"
        "      lifecycle: active\n"
        "      timeDisposition: Invest\n"
        "      functionalFit: good\n"
        "      technicalFit: good\n"
        "      sixRDisposition: Refactor\n"
        "      annualRunCost: '120000'\n"
        "      licenseModel: saas\n"
        "      contractRenewalDate: '2026-09-15'\n"
        "      trustZone: internal\n"
        "    provenance:\n"
        "      - file: facts/sources/brief.md\n"
        "        quote: Annual run cost is 120000 EUR for Orders Service and 80000 EUR for Billing App.\n"
        "  - id: app-billing\n"
        "    type: ApplicationComponent\n"
        "    name: Billing App\n"
        "    owner: fin-team\n"
        "    lastReviewed: '2026-06-01'\n"
        "    properties:\n"
        "      lifecycle: active\n"
        "      timeDisposition: Migrate\n"
        "      functionalFit: good\n"
        "      technicalFit: poor\n"
        "      sixRDisposition: Replatform\n"
        "      annualRunCost: '80000'\n"
        "      trustZone: restricted\n"
        "    provenance:\n"
        "      - file: facts/sources/brief.md\n"
        "        quote: Annual run cost is 120000 EUR for Orders Service and 80000 EUR for Billing App.\n"
        "  - id: app-legacy-erp\n"
        "    type: ApplicationComponent\n"
        "    name: Legacy ERP\n"
        "    owner: fin-team\n"
        "    lastReviewed: '2026-06-01'\n"
        "    properties:\n"
        "      lifecycle: phase-out\n"
        "      timeDisposition: Eliminate\n"
        "      functionalFit: excellent\n"
        "      technicalFit: good\n"
        "      annualRunCost: '50000'\n"
        "    provenance:\n"
        "      - file: facts/sources/brief.md\n"
        "        quote: Legacy ERP is marked Eliminate while still rated excellent functional fit.\n"
        "  - id: data-orders-db\n"
        "    type: DataObject\n"
        "    name: Shared Orders DB\n"
        "    owner: data-team\n"
        "    lastReviewed: '2026-06-01'\n"
        "    properties:\n"
        "      sharedDatabase: 'true'\n"
        "    provenance:\n"
        "      - file: facts/sources/brief.md\n"
        "        quote: Orders Service and Billing App both write directly to the shared Orders DB.\n"
        "  - id: wp-modernise\n"
        "    type: WorkPackage\n"
        "    name: Orders Modernisation\n"
        "    owner: order-team\n"
        "    lastReviewed: '2026-06-01'\n"
        "    provenance:\n"
        "      - file: facts/sources/brief.md\n"
        "        quote: Orders Service migrates from active to phase-out in Target Plateau.\n"
        "  - id: plt-baseline\n"
        "    type: Plateau\n"
        "    name: Baseline 2026\n"
        "    owner: ea-team\n"
        "    lastReviewed: '2026-06-01'\n"
        "    properties:\n"
        "      plateauDate: '2026-01-01'\n"
        "    provenance:\n"
        "      - file: facts/sources/brief.md\n"
        "        quote: Orders Service migrates from active to phase-out in Target Plateau.\n"
        "  - id: plt-target\n"
        "    type: Plateau\n"
        "    name: Target 2027\n"
        "    owner: ea-team\n"
        "    lastReviewed: '2026-06-01'\n"
        "    properties:\n"
        "      plateauDate: '2027-01-01'\n"
        "    plateauOverrides:\n"
        "      app-orders:\n"
        "        lifecycle: phase-out\n"
        "        timeDisposition: Eliminate\n"
        "    provenance:\n"
        "      - file: facts/sources/brief.md\n"
        "        quote: Orders Service migrates from active to phase-out in Target Plateau.\n"
        "relationships:\n"
        "  - id: rel-sbb-abb\n"
        "    type: Realization\n"
        "    source: app-orders\n"
        "    target: abb-iam\n"
        "    provenance:\n"
        "      - file: facts/sources/brief.md\n"
        "        quote: Cloud IAM Pattern requires MFA for all concrete identity solutions.\n"
        "  - id: rel-orders-cap\n"
        "    type: Realization\n"
        "    source: app-orders\n"
        "    target: cap-ordering\n"
        "    provenance:\n"
        "      - file: facts/sources/brief.md\n"
        "        quote: Orders Service and Billing App both write directly to the shared Orders DB.\n"
        "  - id: rel-billing-cap\n"
        "    type: Realization\n"
        "    source: app-billing\n"
        "    target: cap-ordering\n"
        "    provenance:\n"
        "      - file: facts/sources/brief.md\n"
        "        quote: Orders Service and Billing App both write directly to the shared Orders DB.\n"
        "  - id: rel-flow-orders-billing\n"
        "    type: Flow\n"
        "    source: app-orders\n"
        "    target: app-billing\n"
        "    name: Order Events\n"
        "    properties:\n"
        "      integrationPattern: async-event\n"
        "      sla: '99.9%'\n"
        "    provenance:\n"
        "      - file: facts/sources/brief.md\n"
        "        quote: Orders Service and Billing App both write directly to the shared Orders DB.\n"
        "  - id: rel-orders-db\n"
        "    type: Access\n"
        "    source: app-orders\n"
        "    target: data-orders-db\n"
        "    accessType: ReadWrite\n"
        "    provenance:\n"
        "      - file: facts/sources/brief.md\n"
        "        quote: Orders Service and Billing App both write directly to the shared Orders DB.\n"
        "  - id: rel-billing-db\n"
        "    type: Access\n"
        "    source: app-billing\n"
        "    target: data-orders-db\n"
        "    accessType: Write\n"
        "    provenance:\n"
        "      - file: facts/sources/brief.md\n"
        "        quote: Orders Service and Billing App both write directly to the shared Orders DB.\n"
        "  - id: rel-wp-orders\n"
        "    type: Realization\n"
        "    source: wp-modernise\n"
        "    target: app-orders\n"
        "    provenance:\n"
        "      - file: facts/sources/brief.md\n"
        "        quote: Orders Service migrates from active to phase-out in Target Plateau.\n"
        "  - id: rel-plt-base-orders\n"
        "    type: Aggregation\n"
        "    source: plt-baseline\n"
        "    target: app-orders\n"
        "    provenance:\n"
        "      - file: facts/sources/brief.md\n"
        "        quote: Orders Service migrates from active to phase-out in Target Plateau.\n"
        "  - id: rel-plt-target-orders\n"
        "    type: Aggregation\n"
        "    source: plt-target\n"
        "    target: app-orders\n"
        "    provenance:\n"
        "      - file: facts/sources/brief.md\n"
        "        quote: Orders Service migrates from active to phase-out in Target Plateau.\n"
        "  - id: rel-plt-target-billing\n"
        "    type: Aggregation\n"
        "    source: plt-target\n"
        "    target: app-billing\n"
        "    provenance:\n"
        "      - file: facts/sources/brief.md\n"
        "        quote: Orders Service migrates from active to phase-out in Target Plateau.\n",
        encoding="utf-8",
    )
    return root


def _mcp_call(root: Path, tool_name: str, arguments: dict) -> dict:
    srv = serve_mod.Server(root)
    srv.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}})
    resp = srv.handle(
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": tool_name, "arguments": arguments}}
    )
    assert resp is not None and "result" in resp, resp
    return resp["result"]


def test_plateau_overrides_diff_roadmap_and_svg(tmp_path: Path) -> None:
    root = _write_minimal_repo(tmp_path)
    val = validate.validate(root, zone="approved", today=date(2026, 7, 1))
    assert val.ok, val.render()

    pdiff = diff_mod.plateaus(root, "plt-baseline", "plt-target")
    assert pdiff["propertyChanges"], "expected plateauOverrides property diff"
    change = pdiff["propertyChanges"][0]
    assert change["id"] == "app-orders"
    assert change["changes"]["lifecycle"] == {"from": "active", "to": "phase-out"}
    assert change["changes"]["timeDisposition"] == {"from": "Invest", "to": "Eliminate"}
    rendered_diff = diff_mod.render_plateaus(pdiff)
    assert "lifecycle: active -> phase-out" in rendered_diff

    rm = reports.roadmap(root, today=date(2026, 7, 1))
    target_row = next(p for p in rm["plateaus"] if p["id"] == "plt-target")
    assert target_row["overrides"]["app-orders"]["lifecycle"] == "phase-out"

    model, _docs, _cfg = dsl.load(root, "approved")
    svg_1 = render_mod.render_roadmap_svg(model)
    svg_2 = render_mod.render_roadmap_svg(model)
    assert svg_1 == svg_2
    parsed = ET.fromstring(svg_1)
    assert parsed.tag.endswith("svg")
    assert "Baseline 2026" in svg_1
    assert "Target 2027" in svg_1
    assert "Orders Modernisation" in svg_1

    out_path = render_mod.render_roadmap(root)
    assert out_path.is_file()
    assert out_path.name == "roadmap.svg"


def test_abb_to_sbb_inheritance_in_context_rtm_and_arb_pack(tmp_path: Path) -> None:
    root = _write_minimal_repo(tmp_path)

    pack = contextpack.build(root, scope="app-orders", today=date(2026, 7, 1))
    assert "req-mfa" in pack.markdown
    assert "inherited from ABB" in pack.markdown

    rtm_data = analyst.rtm(root).as_dict()
    row = next(r for r in rtm_data["rows"] if r["id"] == "req-mfa")
    assert "app-orders" in row["inheritedBy"]

    arb_en = solution.arb_pack(root, "wp-modernise", today=date(2026, 7, 1), lang="en")
    assert "req-mfa" in arb_en.markdown
    assert "abb-iam" in arb_en.markdown
    assert "Order Management" in arb_en.markdown
    assert "app-orders" in arb_en.data["focusIds"]

    arb_pl = solution.arb_pack(root, "app-orders", today=date(2026, 7, 1), lang="pl")
    assert "Pakiet decyzyjny ARB / HLD" in arb_pl.markdown
    assert "req-mfa" in arb_pl.markdown

    # MCP read-only surface exposes arb_pack
    mcp_arb = _mcp_call(root, "arb_pack", {"scope": "app-orders", "asOf": "2026-07-01"})
    assert not mcp_arb.get("isError")
    assert "req-mfa" in mcp_arb["content"][0]["text"]


def test_apm_tco_debt_and_example_unchanged(tmp_path: Path) -> None:
    root = _write_minimal_repo(tmp_path)
    kpi = reports.kpi(root, today=date(2026, 7, 1))
    assert "tco" in kpi
    tco = kpi["tco"]
    assert tco["currency"] == "EUR"
    assert tco["totalAnnualRunCost"] == 250000.0
    assert tco["byTimeQuadrant"]["Invest"] == 120000.0
    assert tco["byTimeQuadrant"]["Migrate"] == 80000.0
    assert tco["byTimeQuadrant"]["Eliminate"] == 50000.0
    assert tco["byCapability"]["cap-ordering"] == 200000.0
    assert tco["overlappingApplicationsCost"] == 200000.0
    assert len(tco["upcomingRenewals"]) == 1
    assert tco["upcomingRenewals"][0]["id"] == "app-orders"
    assert "250,000.00 EUR/yr" in reports.render_kpi(kpi)

    # Example repo without annualRunCost has no TCO section (opt-in parity)
    example_kpi = reports.kpi(EXAMPLE, today=date(2026, 7, 1))
    assert "tco" not in example_kpi
    example_model, _docs, _cfg = dsl.load(EXAMPLE, "approved")
    assert solution.tco_summary(example_model, today=date(2026, 7, 1)) is None

    # Debt smells: apm-disposition-mismatch and shared-database-integration
    debt = reports.debt(root, today=date(2026, 7, 1))
    kinds = {item["kind"] for item in debt["items"]}
    assert "apm-disposition-mismatch" in kinds
    assert "shared-database-integration" in kinds

    # Docgen emits TCO summary line when annualRunCost is present
    gen = docgen.generate(root)
    ad = gen.path.read_text(encoding="utf-8")
    assert "250,000.00 EUR/yr" in ad


def test_interfaces_icd_csv_md_and_mcp(tmp_path: Path) -> None:
    root = _write_minimal_repo(tmp_path)
    report = solution.interfaces(root)
    assert len(report.rows) == 1
    row = report.rows[0]
    assert row.id == "rel-flow-orders-billing"
    assert row.pattern == "async-event"
    assert row.sla == "99.9%"
    assert row.trust_crossing == "internal -> restricted"
    assert len(report.shared_db) == 1
    assert report.shared_db[0]["id"] == "data-orders-db"

    assert "rel-flow-orders-billing" in solution.render_interfaces(report)
    headers, rows = solution.interfaces_table(report)
    assert "Trust Crossing" in headers
    assert rows[0][0] == "rel-flow-orders-billing"

    csv_out = tmp_path / "icd.csv"
    assert cli.main(["interfaces", "--root", str(root), "--out", str(csv_out)]) == 0
    assert "rel-flow-orders-billing,Flow," in csv_out.read_text(encoding="utf-8")

    md_out = tmp_path / "icd.md"
    assert cli.main(["interfaces", "--root", str(root), "--out", str(md_out)]) == 0
    assert "| rel-flow-orders-billing |" in md_out.read_text(encoding="utf-8")

    mcp_res = _mcp_call(root, "interfaces", {})
    assert not mcp_res.get("isError")
    assert "rel-flow-orders-billing" in mcp_res["content"][0]["text"]


def test_intake_api_and_check_openapi(tmp_path: Path) -> None:
    root = _write_minimal_repo(tmp_path)

    openapi_file = tmp_path / "orders-api.yaml"
    openapi_file.write_text(
        "openapi: 3.1.0\n"
        "info:\n"
        "  title: Orders API\n"
        "  version: 1.0.0\n"
        "components:\n"
        "  securitySchemes:\n"
        "    bearerAuth:\n"
        "      type: http\n"
        "      scheme: bearer\n"
        "paths:\n"
        "  /orders:\n"
        "    get:\n"
        "      operationId: listOrders\n"
        "      summary: List customer orders\n"
        "      security:\n"
        "        - bearerAuth: []\n"
        "    post:\n"
        "      operationId: createOrder\n"
        "      summary: Create order\n",
        encoding="utf-8",
    )
    asyncapi_file = tmp_path / "events.yaml"
    asyncapi_file.write_text(
        "asyncapi: 3.0.0\n"
        "info:\n"
        "  title: Order Events\n"
        "channels:\n"
        "  ordersCreated:\n"
        "    address: orders.created.v1\n"
        "    description: Emitted when an order is created\n",
        encoding="utf-8",
    )

    out_o = root / "facts" / "sources" / "orders-api.md"
    rep_o = solution.intake_api(openapi_file, out_o)
    assert rep_o.kind == "openapi"
    assert rep_o.operations == 2
    assert "bearerAuth" in rep_o.security_schemes
    assert out_o.is_file()

    out_a = root / "facts" / "sources" / "events.md"
    rep_a = solution.intake_api(asyncapi_file, out_a)
    assert rep_a.kind == "asyncapi"
    assert rep_a.operations == 1
    assert out_a.is_file()

    # Governance standards: active bearerAuth required, retired unauthenticated /ping forbidden.
    (root / "standards" / "std-api-auth.yaml").write_text(
        "id: std-api-auth\n"
        "name: Bearer Auth Required on APIs\n"
        "type: organisation\n"
        "lifecycle: active\n"
        "owner: sec-team\n"
        "lastReviewed: '2026-06-01'\n"
        "detect:\n"
        "  - manifest: openapi\n"
        "    dependency: security:bearerauth\n",
        encoding="utf-8",
    )
    (root / "standards" / "std-legacy-ping.yaml").write_text(
        "id: std-legacy-ping\n"
        "name: Legacy Unauthenticated Ping Endpoint\n"
        "type: organisation\n"
        "lifecycle: retired\n"
        "successor: std-api-auth\n"
        "owner: sec-team\n"
        "lastReviewed: '2026-06-01'\n"
        "detect:\n"
        "  - manifest: openapi\n"
        "    dependency: get:/ping\n",
        encoding="utf-8",
    )
    core_path = root / "model" / "approved" / "core.yaml"
    core_path.write_text(
        core_path.read_text(encoding="utf-8").replace(
            "  - id: app-orders\n",
            "  - id: app-orders\n    standards: [std-api-auth]\n",
            1,
        ),
        encoding="utf-8",
    )
    code_repo = tmp_path / "code"
    code_repo.mkdir()
    chk_ok = check_mod.check(root, code_repo, scope="app-orders", openapis=[openapi_file], today=date(2026, 7, 1))
    assert chk_ok.ok and not chk_ok.warnings, chk_ok.render()

    no_auth_api = tmp_path / "public-api.yaml"
    no_auth_api.write_text(
        "openapi: 3.0.3\n"
        "info:\n"
        "  title: Public API\n"
        "paths:\n"
        "  /ping:\n"
        "    get:\n"
        "      summary: Health\n",
        encoding="utf-8",
    )
    chk_fail = check_mod.check(root, code_repo, scope="app-orders", openapis=[no_auth_api], today=date(2026, 7, 1))
    assert not chk_fail.ok
    assert "CHK002" in {f.code for f in chk_fail.errors}
    assert "CHK005" in {f.code for f in chk_fail.warnings}


def test_delta_saas_shadow_it_discovery(tmp_path: Path) -> None:
    root = _write_minimal_repo(tmp_path)
    sso_csv = tmp_path / "okta-apps.csv"
    sso_csv.write_text(
        "Application Name,Active Users,Monthly Spend\n"
        "Orders Service,120,4000\n"
        "OrderHub SaaS,12,200\n"
        "Rogue Notion Workspace,45,900\n"
        "Shadow Miro Board,30,600\n",
        encoding="utf-8",
    )
    data = reports.delta(root, saas_export=sso_csv)
    shadow = data["saasShadow"]
    assert shadow["observed"] == 4
    # Orders Service matches element name; OrderHub SaaS matches entity alias
    assert "Orders Service" in shadow["known"]
    assert "OrderHub SaaS" in shadow["known"]
    assert shadow["shadowCandidates"] == ["Rogue Notion Workspace", "Shadow Miro Board"]
    rendered = reports.render_delta(data)
    assert "Rogue Notion Workspace" in rendered
    assert "Shadow Miro Board" in rendered

    # CLI exit 0 with --saas-export
    rc = cli.main(["delta", "--root", str(root), "--saas-export", str(sso_csv)])
    assert rc == 0
