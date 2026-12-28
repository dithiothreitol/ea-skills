"""Phase 10A tests: ArchiMate 3.2 relationship attributes, REL003-REL006 semantics,
Data Architecture CRUD matrix, data-contract intake (ODCS/dbt/JSON Schema/SQL DDL),
check --datacontract, split-brain/unwritten debt smells, and RDY013-RDY015 readiness.
"""

from __future__ import annotations

import json
import subprocess
from datetime import date
from pathlib import Path

import pytest

from easkills import (
    aoef,
    check as check_mod,
    cli,
    data_arch,
    diff as diff_mod,
    dsl,
    facts,
    impact,
    importer,
    readiness,
    reports,
    serve,
    validate,
)

TODAY = date(2026, 7, 30)


def _make_repo(tmp_path: Path, name: str = "repo") -> Path:
    root = tmp_path / name
    (root / "facts" / "sources").mkdir(parents=True)
    (root / "facts" / "register").mkdir(parents=True)
    (root / "model" / "approved").mkdir(parents=True)
    (root / "model" / "staging").mkdir(parents=True)
    (root / "standards").mkdir(parents=True)
    (root / "governance-log" / "decisions").mkdir(parents=True)
    (root / "governance-log" / "dispensations").mkdir(parents=True)
    (root / "governance-log" / "approvals").mkdir(parents=True)
    (root / "ea.config.yaml").write_text("name: Data Arch Test\n", encoding="utf-8", newline="\n")
    return root


# ------------------------------------------- ArchiMate 3.2 relationship attributes & round-trip


def test_relationship_attributes_round_trip_xsd_and_import(tmp_path):
    repo = _make_repo(tmp_path, "src")
    (repo / "model" / "approved" / "model.yaml").write_text(
        "elements:\n"
        "  - id: app-writer\n"
        "    type: ApplicationComponent\n"
        "    name: Writer App\n"
        "    owner: data@example.test\n"
        "    lastReviewed: 2026-07-15\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: data-orders\n"
        "    type: DataObject\n"
        "    name: Orders\n"
        "    owner: data@example.test\n"
        "    lastReviewed: 2026-07-15\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: driver-growth\n"
        "    type: Driver\n"
        "    name: Revenue Growth\n"
        "    owner: biz@example.test\n"
        "    lastReviewed: 2026-07-15\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: goal-fast\n"
        "    type: Goal\n"
        "    name: Fast Checkout\n"
        "    owner: biz@example.test\n"
        "    lastReviewed: 2026-07-15\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "relationships:\n"
        "  - id: rel-access\n"
        "    type: Access\n"
        "    source: app-writer\n"
        "    target: data-orders\n"
        "    accessType: ReadWrite\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: rel-influence\n"
        "    type: Influence\n"
        "    source: goal-fast\n"
        "    target: driver-growth\n"
        "    modifier: '++'\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: rel-assoc\n"
        "    type: Association\n"
        "    source: app-writer\n"
        "    target: goal-fast\n"
        "    isDirected: true\n"
        "    assumed: true\n"
        "    rationale: test\n",
        encoding="utf-8",
        newline="\n",
    )
    report = validate.validate(repo, zone="approved", today=TODAY)
    assert report.ok, report.render()

    xml_path = tmp_path / "exchange.xml"
    compiled = aoef.compile_model(repo, zone="approved", out=xml_path)
    assert not compiled.schema_errors, compiled.schema_errors
    xml_text = xml_path.read_text(encoding="utf-8")
    assert 'accessType="ReadWrite"' in xml_text
    assert 'modifier="++"' in xml_text
    assert 'isDirected="true"' in xml_text

    # Round-trip import preserves all three attributes.
    dest = _make_repo(tmp_path, "dest")
    importer.import_exchange(dest, xml_path, ids="identifiers")
    imported, _docs, _cfg = dsl.load(dest, "staging")
    assert imported.relationships["rel-access"].access_type == "ReadWrite"
    assert imported.relationships["rel-influence"].modifier == "++"
    assert imported.relationships["rel-assoc"].is_directed is True

    # Impact propagates forward on Write/ReadWrite Access (writer -> DataObject).
    imp = impact.analyse(repo, scope="app-writer", today=TODAY)
    assert "data-orders" in {h.element for h in imp.affected}


# ------------------------------------------- REL003, REL004, REL005, REL006


def test_rel003_undirected_vs_directed_association(tmp_path):
    repo = _make_repo(tmp_path)
    (repo / "model" / "approved" / "a.yaml").write_text(
        "elements:\n"
        "  - id: app-a\n"
        "    type: ApplicationComponent\n"
        "    name: App A\n"
        "    owner: t@example.test\n"
        "    lastReviewed: 2026-07-01\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: app-b\n"
        "    type: ApplicationComponent\n"
        "    name: App B\n"
        "    owner: t@example.test\n"
        "    lastReviewed: 2026-07-01\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "relationships:\n"
        "  - id: r1\n"
        "    type: Association\n"
        "    source: app-a\n"
        "    target: app-b\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: r2\n"
        "    type: Association\n"
        "    source: app-b\n"
        "    target: app-a\n"
        "    assumed: true\n"
        "    rationale: test\n",
        encoding="utf-8",
        newline="\n",
    )
    rep = validate.validate(repo, zone="approved", today=TODAY)
    assert "REL003" in {f.code for f in rep.warnings}

    # Directed associations in opposite directions are distinct, not duplicates.
    txt = (repo / "model" / "approved" / "a.yaml").read_text(encoding="utf-8")
    txt = txt.replace("target: app-b\n", "target: app-b\n    isDirected: true\n").replace(
        "target: app-a\n", "target: app-a\n    isDirected: true\n"
    )
    (repo / "model" / "approved" / "a.yaml").write_text(txt, encoding="utf-8", newline="\n")
    rep_dir = validate.validate(repo, zone="approved", today=TODAY)
    assert "REL003" not in {f.code for f in rep_dir.warnings}


def test_rel004_junction_degree_mixed_types_and_illegal_end_to_end(tmp_path):
    repo = _make_repo(tmp_path)
    (repo / "model" / "approved" / "j.yaml").write_text(
        "elements:\n"
        "  - id: junc-degree1\n"
        "    type: Junction\n"
        "    name: Dangling Junction\n"
        "    owner: t@example.test\n"
        "    lastReviewed: 2026-07-01\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: junc-illegal-route\n"
        "    type: Junction\n"
        "    name: Illegal Route Junction\n"
        "    owner: t@example.test\n"
        "    lastReviewed: 2026-07-01\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: data-x\n"
        "    type: DataObject\n"
        "    name: Data X\n"
        "    owner: t@example.test\n"
        "    lastReviewed: 2026-07-01\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: actor-x\n"
        "    type: BusinessActor\n"
        "    name: Actor X\n"
        "    owner: t@example.test\n"
        "    lastReviewed: 2026-07-01\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "relationships:\n"
        "  - id: r-d1\n"
        "    type: Serving\n"
        "    source: actor-x\n"
        "    target: junc-degree1\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: r-in\n"
        "    type: Serving\n"
        "    source: data-x\n"
        "    target: junc-illegal-route\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: r-out\n"
        "    type: Serving\n"
        "    source: junc-illegal-route\n"
        "    target: actor-x\n"
        "    assumed: true\n"
        "    rationale: test\n",
        encoding="utf-8",
        newline="\n",
    )
    rep = validate.validate(repo, zone="approved", today=TODAY)
    rel004 = {f.concept for f in rep.errors if f.code == "REL004"}
    assert {"junc-degree1", "junc-illegal-route"} <= rel004


def test_rel005_specialization_cycle_and_rel006_wrong_attribute(tmp_path):
    repo = _make_repo(tmp_path)
    (repo / "model" / "approved" / "s.yaml").write_text(
        "elements:\n"
        "  - id: app-a\n"
        "    type: ApplicationComponent\n"
        "    name: App A\n"
        "    owner: t@example.test\n"
        "    lastReviewed: 2026-07-01\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: app-b\n"
        "    type: ApplicationComponent\n"
        "    name: App B\n"
        "    owner: t@example.test\n"
        "    lastReviewed: 2026-07-01\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "relationships:\n"
        "  - id: r-sp1\n"
        "    type: Specialization\n"
        "    source: app-a\n"
        "    target: app-b\n"
        "    modifier: '+'\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: r-sp2\n"
        "    type: Specialization\n"
        "    source: app-b\n"
        "    target: app-a\n"
        "    assumed: true\n"
        "    rationale: test\n",
        encoding="utf-8",
        newline="\n",
    )
    rep = validate.validate(repo, zone="approved", today=TODAY)
    assert "REL005" in {f.code for f in rep.errors}
    assert "REL006" in {f.code for f in rep.warnings}


# ------------------------------------------- CRUD matrix, debt smells & RDY013-RDY015


def test_crud_matrix_debt_smells_readiness_and_mcp(tmp_path):
    repo = _make_repo(tmp_path)
    (repo / "model" / "approved" / "data.yaml").write_text(
        "elements:\n"
        "  - id: bo-customer\n"
        "    type: BusinessObject\n"
        "    name: Customer\n"
        "    owner: biz@example.test\n"
        "    lastReviewed: 2026-07-01\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: app-crm\n"
        "    type: ApplicationComponent\n"
        "    name: CRM\n"
        "    owner: crm@example.test\n"
        "    lastReviewed: 2026-07-01\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: app-erp\n"
        "    type: ApplicationComponent\n"
        "    name: ERP\n"
        "    owner: erp@example.test\n"
        "    lastReviewed: 2026-07-01\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: data-customer\n"
        "    type: DataObject\n"
        "    name: Customer Record\n"
        "    owner: crm@example.test\n"
        "    lastReviewed: 2026-07-01\n"
        "    properties:\n"
        "      dataClassification: confidential\n"
        "      dataSteward: data-office@example.test\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: data-readonly\n"
        "    type: DataObject\n"
        "    name: Reference Rates\n"
        "    owner: fin@example.test\n"
        "    lastReviewed: 2026-07-01\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "relationships:\n"
        "  - id: r-crm-w\n"
        "    type: Access\n"
        "    source: app-crm\n"
        "    target: data-customer\n"
        "    accessType: ReadWrite\n"
        "    properties:\n"
        "      crud: CRU\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: r-erp-w\n"
        "    type: Access\n"
        "    source: app-erp\n"
        "    target: data-customer\n"
        "    accessType: Write\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: r-erp-r\n"
        "    type: Access\n"
        "    source: app-erp\n"
        "    target: data-readonly\n"
        "    accessType: Read\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: r-real\n"
        "    type: Realization\n"
        "    source: data-customer\n"
        "    target: bo-customer\n"
        "    assumed: true\n"
        "    rationale: test\n",
        encoding="utf-8",
        newline="\n",
    )
    matrix = data_arch.crud_matrix(repo, zone="approved")
    assert [d.id for d in matrix.split_brain] == ["data-customer"]
    assert [d.id for d in matrix.unwritten] == ["data-readonly"]
    assert matrix.cells["app-crm"]["data-customer"] == "CRU"
    assert matrix.cells["app-erp"]["data-customer"] == "W"
    assert matrix.cells["app-erp"]["data-readonly"] == "R"

    # CLI CSV and JSON outputs work deterministically.
    csv_out = tmp_path / "crud.csv"
    json_out = tmp_path / "crud.json"
    assert cli.main(["crud-matrix", "--root", str(repo), "--out", str(csv_out), "--json", str(json_out)]) == 0
    assert "System of Record" in csv_out.read_text(encoding="utf-8")
    assert json.loads(json_out.read_text(encoding="utf-8"))["counts"]["splitBrain"] == 1

    # Debt register emits both new data smells.
    debt = reports.debt(repo, today=TODAY)
    kinds = {(item["kind"], item["concept"]) for item in debt["items"]}
    assert ("split-brain-master-data", "data-customer") in kinds
    assert ("unwritten-data-object", "data-readonly") in kinds

    # Readiness emits RDY013, RDY014, RDY015 on data-readonly (not on data-customer).
    rdy = readiness.analyse(repo, zone="approved")
    rdy_pairs = {(f.code, f.concept) for f in rdy.warnings}
    assert ("RDY013", "data-readonly") in rdy_pairs
    assert ("RDY014", "data-readonly") in rdy_pairs
    assert ("RDY015", "data-readonly") in rdy_pairs
    assert ("RDY013", "data-customer") not in rdy_pairs

    # MCP server exposes crud_matrix read-only.
    server = serve.Server(repo)
    server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}})
    resp = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "crud_matrix", "arguments": {}}})
    assert resp["result"]["isError"] is False
    assert resp["result"]["structuredContent"]["counts"]["splitBrain"] == 1


# ------------------------------------------- Data-contract intake & check --datacontract


@pytest.mark.parametrize(
    ("filename", "content", "expected_kind", "expected_dataset", "expected_field"),
    [
        (
            "orders.odcs.yaml",
            "apiVersion: v3.0.0\nkind: DataContract\nname: Orders Contract\nschema:\n"
            "  - name: orders\n    description: Canonical orders table\n    properties:\n"
            "      - name: order_id\n        logicalType: string\n        primaryKey: true\n        required: true\n",
            "odcs",
            "orders",
            "order_id",
        ),
        (
            "schema.yml",
            "version: 2\nmodels:\n  - name: fct_orders\n    description: Fact orders\n"
            "    columns:\n      - name: order_id\n        data_type: bigint\n        tests: [unique, not_null]\n",
            "dbt",
            "fct_orders",
            "order_id",
        ),
        (
            "customer.schema.json",
            '{"$schema":"https://json-schema.org/draft/2020-12/schema","title":"CustomerEvent",'
            '"type":"object","required":["customer_id"],"properties":{"customer_id":{"type":"string","format":"uuid"}}}',
            "json-schema",
            "CustomerEvent",
            "customer_id",
        ),
        (
            "schema.sql",
            "-- Orders schema\nCREATE TABLE public.orders (\n"
            "  order_id BIGINT PRIMARY KEY NOT NULL,\n"
            "  customer_id BIGINT NOT NULL REFERENCES customers(id)\n);\n",
            "sql-ddl",
            "public.orders",
            "order_id",
        ),
    ],
)
def test_intake_datacontract_all_four_formats_and_fact_verification(
    tmp_path, filename, content, expected_kind, expected_dataset, expected_field
):
    repo = _make_repo(tmp_path)
    src = tmp_path / filename
    src.write_text(content, encoding="utf-8", newline="\n")
    assert cli.main(["intake-datacontract", "--root", str(repo), "--file", str(src)]) == 0
    md = repo / "facts" / "sources" / f"{src.stem}.md"
    text = md.read_text(encoding="utf-8")
    assert f"`{expected_kind}`" in text
    assert f"## Dataset: {expected_dataset}" in text
    assert expected_field in text

    # A fact citing a row in the generated markdown passes validate-facts cleanly.
    row_line = next(line for line in text.splitlines() if line.startswith(f"| {expected_field} |"))
    (repo / "facts" / "register" / "dc.yaml").write_text(
        f"facts:\n  - id: fact-field\n    statement: Dataset {expected_dataset} carries {expected_field}.\n"
        f"    provenance:\n      - file: facts/sources/{src.stem}.md\n        quote: {json.dumps(row_line)}\n",
        encoding="utf-8",
        newline="\n",
    )
    frep = facts.validate_facts(repo)
    assert frep.ok, frep.render()


def test_check_datacontract_detects_retired_and_active_standards(tmp_path):
    ea = _make_repo(tmp_path, "ea")
    (ea / "standards" / "std-odcs.yaml").write_text(
        "id: std-odcs\nname: ODCS Data Contract Standard\ntype: industry\nlifecycle: active\nowner: data@example.test\n"
        "detect:\n  - manifest: datacontract\n    dependency: format:odcs\n",
        encoding="utf-8",
        newline="\n",
    )
    (ea / "standards" / "std-legacy-ddl.yaml").write_text(
        "id: std-legacy-ddl\nname: Unversioned Raw SQL DDL\ntype: organisation\nlifecycle: retired\nowner: data@example.test\n"
        "successor: std-odcs\n"
        "detect:\n  - manifest: datacontract\n    dependency: format:sql-ddl\n",
        encoding="utf-8",
        newline="\n",
    )
    (ea / "model" / "approved" / "app.yaml").write_text(
        "elements:\n"
        "  - id: app-orders\n"
        "    type: ApplicationComponent\n"
        "    name: Orders Service\n"
        "    owner: orders@example.test\n"
        "    lastReviewed: 2026-07-01\n"
        "    standards: [std-odcs]\n"
        "    assumed: true\n"
        "    rationale: test\n",
        encoding="utf-8",
        newline="\n",
    )
    svc = tmp_path / "orders-repo"
    svc.mkdir()
    odcs = svc / "orders.odcs.yaml"
    odcs.write_text("apiVersion: v3.0.0\nschema:\n  - name: orders\n    properties:\n      - name: id\n", encoding="utf-8")
    ddl = svc / "legacy.sql"
    ddl.write_text("CREATE TABLE legacy_orders (id INT PRIMARY KEY);\n", encoding="utf-8")

    clean = check_mod.check(ea, svc, scope="app-orders", today=TODAY, datacontracts=[odcs])
    assert clean.ok and not clean.warnings, clean.render()

    broken = check_mod.check(ea, svc, scope="app-orders", today=TODAY, datacontracts=[odcs, ddl])
    assert not broken.ok
    assert "CHK002" in {f.code for f in broken.errors}
