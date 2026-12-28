"""Regression tests for 0.24.0: multi-host portability, MCP protocol negotiation,
and P1 analytics / regulatory / security / intake / scoring / layout stabilization.
"""

from __future__ import annotations

import csv
import io
import json
import os
import shutil
import subprocess
import sys
import unicodedata
from datetime import date
from pathlib import Path

import pytest
import yaml

from easkills import (
    airegister,
    alignment,
    aoef,
    cli,
    contextpack,
    diff as diff_mod,
    docgen,
    dora,
    dora_its,
    dsl,
    githooks,
    impact,
    intake,
    maturity,
    propose,
    query,
    readiness,
    redact,
    reference,
    scaffold,
    score,
    security,
    serve,
    tabular,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2026, 7, 30)


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", "-C", str(root), *args],
        check=True,
        capture_output=True,
    )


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
    (root / "ea.config.yaml").write_text("name: Test EA\n", encoding="utf-8", newline="\n")
    return root


# --------------------------------------------------------------- Multi-host & Git hooks


def test_install_git_hooks_creates_and_protects_foreign_hook(tmp_path):
    if not shutil.which("git"):
        pytest.skip("git is not installed")
    repo = tmp_path / "ea"
    scaffold.init(repo)
    _git(repo, "init", "-q")

    # Foreign hook is not overwritten without --force.
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text("#!/bin/sh\necho custom\n", encoding="utf-8")
    with pytest.raises(githooks.GitHookError, match="--force"):
        githooks.install(repo)

    installed = githooks.install(repo, force=True)
    assert installed == hook
    assert githooks.HOOK_MARKER in hook.read_text(encoding="utf-8")

    # CLI exit code 0 when idempotently re-installing our own hook.
    assert cli.main(["install-git-hooks", "--root", str(repo)]) == 0


def test_pre_commit_blocks_unsealed_approved_edit_and_gates_staging(tmp_path):
    repo = _make_repo(tmp_path)
    (repo / "model" / "approved" / "app.yaml").write_text(
        "elements:\n"
        "  - id: app-a\n"
        "    type: ApplicationComponent\n"
        "    name: App A\n"
        "    owner: team@example.test\n"
        "    lastReviewed: 2026-07-01\n"
        "    assumed: true\n"
        "    rationale: test\n",
        encoding="utf-8",
        newline="\n",
    )
    # Unsealed approved zone staged directly -> refused with APR001.
    res = githooks.run_pre_commit(repo, staged_paths=["model/approved/app.yaml"])
    assert not res.ok
    assert any("APR001" in m for m in res.messages)

    # Staging invalid relationship -> refused.
    (repo / "model" / "staging" / "bad.yaml").write_text(
        "relationships:\n"
        "  - id: rel-bad\n"
        "    type: Serving\n"
        "    source: app-a\n"
        "    target: missing-id\n"
        "    assumed: true\n"
        "    rationale: test\n",
        encoding="utf-8",
        newline="\n",
    )
    res_staging = githooks.run_pre_commit(repo, staged_paths=["model/staging/bad.yaml"])
    assert not res_staging.ok
    assert any("REF001" in m for m in res_staging.messages)


def test_powershell_wrapper_runs_on_windows():
    ps = shutil.which("powershell") or shutil.which("pwsh")
    if os.name != "nt" or not ps:
        pytest.skip("Windows PowerShell not available")
    env = {**os.environ, "EASKILLS_PYTHON": sys.executable}
    done = subprocess.run(
        [ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(REPO_ROOT / "bin" / "easkills.ps1"), "oracle-info"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=30,
    )
    assert done.returncode == 0, done.stderr
    assert "ArchiMate version" in done.stdout


# --------------------------------------------------------------- MCP protocol & pagination


def test_mcp_protocol_version_gating_and_pagination(example_root):
    # 2024-11-05 omits annotations, structuredContent, and resource title.
    s_old = serve.Server(example_root)
    init_old = s_old.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}})
    assert init_old["result"]["protocolVersion"] == "2024-11-05"
    tools_old = s_old.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})["result"]["tools"]
    assert all("annotations" not in t for t in tools_old)
    call_old = s_old.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "doctor", "arguments": {}}})["result"]
    assert "structuredContent" not in call_old
    res_old = s_old.handle({"jsonrpc": "2.0", "id": 4, "method": "resources/list", "params": {}})["result"]["resources"]
    assert all("title" not in r for r in res_old)

    # 2025-03-26 includes annotations on tools/list but not structuredContent.
    s_mid = serve.Server(example_root)
    s_mid.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}})
    tools_mid = s_mid.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})["result"]["tools"]
    assert all("annotations" in t for t in tools_mid)
    call_mid = s_mid.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "doctor", "arguments": {}}})["result"]
    assert "structuredContent" not in call_mid

    # 2025-06-18 includes annotations, structuredContent, and resource titles.
    s_new = serve.Server(example_root)
    s_new.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}})
    call_new = s_new.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "doctor", "arguments": {}}})["result"]
    assert "structuredContent" in call_new
    res_new = s_new.handle({"jsonrpc": "2.0", "id": 4, "method": "resources/list", "params": {}})["result"]["resources"]
    assert all("title" in r for r in res_new)

    # Invalid pagination cursor returns -32602.
    bad_cursor = s_new.handle({"jsonrpc": "2.0", "id": 5, "method": "resources/list", "params": {"cursor": "not-an-int"}})
    assert bad_cursor["error"]["code"] == -32602


def test_mcp_easkills_root_env_fallback(tmp_path, monkeypatch):
    monkeypatch.setenv("EASKILLS_ROOT", str(tmp_path))
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    assert serve.default_root() == tmp_path


# --------------------------------------------------------------- Wave 2 P1 analytics & regulatory


def test_maturity_governance_level_2_unlocks_with_standards_and_zero_dispensations(tmp_path):
    repo = _make_repo(tmp_path)
    (repo / "standards" / "std-a.yaml").write_text(
        "id: std-a\nname: Standard A\ntype: organisational\nlifecycle: active\nowner: ea@example.test\n",
        encoding="utf-8",
        newline="\n",
    )
    report = maturity.assess(repo, today=TODAY)
    gov = next(r for r in report.results if r.dimension.key == "governance")
    assert gov.level >= 2
    assert report.metrics["expiredDispensations"].population == 1


def test_impact_on_motivation_element_walks_applies_to_without_sideways_leak(example_root):
    # Forward appliesTo works when the scope itself is a motivation element.
    req_report = impact.analyse(example_root, scope="req-po-retention", today=TODAY)
    affected_ids = {item.element for item in req_report.affected}
    assert {"app-erp-core", "data-order-record"} <= affected_ids

    # When the scope is an application, it must NOT jump sideways via shared requirements
    # to another bound target (`data-order-record`).
    app_report = impact.analyse(example_root, scope="app-erp-core", today=TODAY)
    assert "req-po-retention" in {item.element for item in app_report.affected}
    assert "data-order-record" not in {item.element for item in app_report.affected}


def test_security_non_security_category_and_exposure_start_and_crossings(tmp_path):
    repo = _make_repo(tmp_path)
    (repo / "model" / "approved" / "sec.yaml").write_text(
        "elements:\n"
        "  - id: req-ops\n"
        "    type: Requirement\n"
        "    name: Ops Naming Requirement\n"
        "    owner: ea@example.test\n"
        "    lastReviewed: 2026-07-01\n"
        "    appliesTo: [app-pub]\n"
        "    properties:\n"
        "      category: operational\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: app-pub\n"
        "    type: ApplicationComponent\n"
        "    name: Public App\n"
        "    owner: sec@example.test\n"
        "    lastReviewed: 2026-07-01\n"
        "    properties:\n"
        "      exposure: public\n"
        "      trustZone: dmz\n"
        "      dataClassification: restricted\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: app-int\n"
        "    type: ApplicationComponent\n"
        "    name: Internal App\n"
        "    owner: sec@example.test\n"
        "    lastReviewed: 2026-07-01\n"
        "    properties:\n"
        "      trustZone: core\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "relationships:\n"
        "  - id: rel-1\n"
        "    type: Flow\n"
        "    source: app-pub\n"
        "    target: app-int\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: rel-2\n"
        "    type: Serving\n"
        "    source: app-int\n"
        "    target: app-pub\n"
        "    assumed: true\n"
        "    rationale: test\n",
        encoding="utf-8",
        newline="\n",
    )
    from easkills import validate as validate_mod

    findings = validate_mod.validate(repo, zone="approved", today=TODAY).findings
    codes = {f.code for f in findings}
    assert "SEC001" in codes, "non-security operational requirement must not silence SEC001"
    assert "SEC002" in codes

    exp = security.exposure(repo, zone="approved")
    [path] = exp.surfaces
    assert "app-pub" in path.ungoverned, "ungoverned public start element must be reported"
    assert len(path.boundaries) == 2, "all crossing edges among reached nodes must be reported"


def test_dora_and_ai_act_multihop_functions_and_gpai_role(tmp_path):
    repo = _make_repo(tmp_path)
    (repo / "model" / "approved" / "reg.yaml").write_text(
        "elements:\n"
        "  - id: app-pay\n"
        "    type: ApplicationComponent\n"
        "    name: Pay Engine\n"
        "    owner: ops@example.test\n"
        "    lastReviewed: 2026-07-01\n"
        "    properties:\n"
        "      regulatoryScope: dora\n"
        "      doraCriticality: critical\n"
        "      provider: Vendor SA\n"
        "      contractRef: CON-1\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: svc-pay\n"
        "    type: ApplicationService\n"
        "    name: Pay API\n"
        "    owner: ops@example.test\n"
        "    lastReviewed: 2026-07-01\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: proc-pay\n"
        "    type: BusinessProcess\n"
        "    name: Process Payment\n"
        "    owner: ops@example.test\n"
        "    lastReviewed: 2026-07-01\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: app-llm\n"
        "    type: ApplicationComponent\n"
        "    name: Foundation Model\n"
        "    owner: ai@example.test\n"
        "    lastReviewed: 2026-07-01\n"
        "    properties:\n"
        "      regulatoryScope: ai-act\n"
        "      aiRole: gpai-provider\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "relationships:\n"
        "  - id: r1\n"
        "    type: Realization\n"
        "    source: app-pay\n"
        "    target: svc-pay\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: r2\n"
        "    type: Serving\n"
        "    source: svc-pay\n"
        "    target: proc-pay\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: r3\n"
        "    type: Serving\n"
        "    source: app-llm\n"
        "    target: svc-pay\n"
        "    assumed: true\n"
        "    rationale: test\n",
        encoding="utf-8",
        newline="\n",
    )
    reg = dora.build(repo, today=TODAY)
    assert reg.entries[0].functions == ["proc-pay"], "multi-hop app -> service -> process must resolve"
    assert "REG004" not in {f.code for f in reg.findings}

    ai_reg = airegister.build(repo, today=TODAY)
    assert ai_reg.entries[0].functions == ["proc-pay"]
    assert "AIR001" not in {f.code for f in ai_reg.findings}, "gpai-provider is exempt from Art. 6 AIR001"


def test_dora_its_csv_injection_neutralization_lei_consistency_and_pl(tmp_path):
    assert dora_its._safe_csv_cell("=CMD|' /C calc'!A0").startswith("'=")
    assert dora_its._safe_csv_cell("+SUM(A1:A2)").startswith("'+")
    assert dora_its._safe_csv_cell("@SUM(1+1)").startswith("'@")
    assert dora_its._safe_csv_cell("-12.5") == "-12.5"
    assert "B_99.01" in dora_its.NOT_EXPORTED

    finco = REPO_ROOT / "eval" / "fixtures" / "finco"
    reg = dora.build(finco, today=TODAY)
    out_dir = tmp_path / "its-pl"
    # Conflicting LEIs for PaySwitch AG must leave BOTH B_05.01 and B_02.02 empty (no orphan FK).
    dora_its.export(
        reg,
        out_dir,
        {"app-card-processing": "529900T8BM49AURSDO55", "service-payment-initiation": "529900ABCDEFGHIJKL01"},
        lang="pl",
    )
    b0202 = list(csv.DictReader(io.StringIO((out_dir / "B_02.02.csv").read_text(encoding="utf-8"))))
    for row in b0202:
        if row[next(k for k in row if k.startswith("B_02.02.0010"))] == "CTR-2025-PAY-001":
            assert row[next(k for k in row if k.startswith("B_02.02.0030"))] == ""
    readme = (out_dir / "README.md").read_text(encoding="utf-8")
    assert "Rejestr informacji DORA" in readme and "B_99.01" in readme


def test_readiness_rdy011_does_not_mask_unserved_sibling_stage(tmp_path):
    repo = _make_repo(tmp_path)
    (repo / "model" / "approved" / "vs.yaml").write_text(
        "elements:\n"
        "  - id: vs-parent\n"
        "    type: ValueStream\n"
        "    name: Order to Cash\n"
        "    owner: ea@example.test\n"
        "    lastReviewed: 2026-07-01\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: vs-stage-1\n"
        "    type: ValueStream\n"
        "    name: Capture\n"
        "    owner: ea@example.test\n"
        "    lastReviewed: 2026-07-01\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: vs-stage-2\n"
        "    type: ValueStream\n"
        "    name: Settle\n"
        "    owner: ea@example.test\n"
        "    lastReviewed: 2026-07-01\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: cap-1\n"
        "    type: Capability\n"
        "    name: Order Capture\n"
        "    owner: ea@example.test\n"
        "    lastReviewed: 2026-07-01\n"
        "    properties:\n"
        "      assessment: strong\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "relationships:\n"
        "  - id: c1\n"
        "    type: Composition\n"
        "    source: vs-parent\n"
        "    target: vs-stage-1\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: c2\n"
        "    type: Composition\n"
        "    source: vs-parent\n"
        "    target: vs-stage-2\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: s1\n"
        "    type: Serving\n"
        "    source: cap-1\n"
        "    target: vs-stage-1\n"
        "    assumed: true\n"
        "    rationale: test\n",
        encoding="utf-8",
        newline="\n",
    )
    report = readiness.analyse(repo, zone="approved")
    rdy011 = [f.concept for f in report.findings if f.code == "RDY011"]
    assert rdy011 == ["vs-stage-2"], "unserved sibling stage must not be masked by a served sibling"


def test_reference_binary_sha256sum_format_and_hidden_dirs(tmp_path):
    repo = _make_repo(tmp_path)
    (repo / "reference" / ".hidden").mkdir(parents=True)
    pack = repo / "reference" / "demo"
    pack.mkdir(parents=True)
    (pack / "model.yaml").write_text("name: Demo\nnodes:\n  - id: d1\n    name: Node 1\n", encoding="utf-8", newline="\n")
    (pack / "NOTICE.md").write_text("Structure verified 2026-07-01.\n", encoding="utf-8", newline="\n")
    reference.write_pins(pack)
    # Rewrite with binary-mode `*` prefix as produced by `sha256sum -b`.
    sums = (pack / "SHA256SUMS").read_text(encoding="utf-8").replace("  ", " *")
    (pack / "SHA256SUMS").write_text(sums, encoding="utf-8", newline="\n")

    assert reference.pack_names(repo) == ["demo"]
    loaded = reference.load(repo)
    assert len(loaded) == 1 and not loaded[0].refused


def test_propose_dry_run_and_print_allow_existing_target_and_stride_does_not_suppress_fria(tmp_path):
    aico = REPO_ROOT / "eval" / "fixtures" / "aico"
    repo = tmp_path / "aico"
    shutil.copytree(aico, repo)
    # Add a STRIDE threat Assessment binding app-credit-scoring; Art. 27 FRIA must still be proposed!
    (repo / "model" / "staging").mkdir(exist_ok=True)
    (repo / "model" / "staging" / "proposed-ai-act-fria.yaml").write_text("# existing\n", encoding="utf-8")
    (repo / "model" / "approved" / "threat.yaml").write_text(
        "elements:\n"
        "  - id: asm-threat-credit-boundary\n"
        "    type: Assessment\n"
        "    name: Threat assessment across dmz -> core\n"
        "    documentation: STRIDE review of boundary crossing.\n"
        "    owner: sec@example.test\n"
        "    lastReviewed: 2026-07-01\n"
        "    appliesTo: [app-credit-scoring]\n"
        "    assumed: true\n"
        "    rationale: test\n",
        encoding="utf-8",
        newline="\n",
    )
    rep = propose.propose(repo, source="ai-act", as_of=TODAY, dry_run=True)
    assert [p.id for p in rep.proposals] == ["asm-fria-app-credit-scoring"]
    rep_print = propose.propose(repo, source="ai-act", as_of=TODAY, print_only=True)
    assert "asm-fria-app-credit-scoring" in rep_print.content


def test_diff_since_tracks_stakeholders_and_concerns(tmp_path):
    if not shutil.which("git"):
        pytest.skip("git is not installed")
    repo = _make_repo(tmp_path)
    (repo / "model" / "approved" / "s.yaml").write_text(
        "stakeholders:\n"
        "  - id: sh-cio\n"
        "    name: CIO\n"
        "    concerns: [c-1]\n"
        "concerns:\n"
        "  - id: c-1\n"
        "    statement: Old concern\n",
        encoding="utf-8",
        newline="\n",
    )
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "initial")

    (repo / "model" / "approved" / "s.yaml").write_text(
        "stakeholders:\n"
        "  - id: sh-cio\n"
        "    name: Chief Information Officer\n"
        "    concerns: [c-1]\n"
        "concerns:\n"
        "  - id: c-1\n"
        "    statement: Updated concern\n",
        encoding="utf-8",
        newline="\n",
    )
    data = diff_mod.since(repo, "HEAD")
    assert any(c["id"] == "sh-cio" for c in data["stakeholders"]["changed"])
    assert any(c["id"] == "c-1" for c in data["concerns"]["changed"])


def test_contextpack_filters_non_standing_decisions_and_checks_binding_freshness(tmp_path):
    repo = _make_repo(tmp_path)
    (repo / "model" / "approved" / "m.yaml").write_text(
        "elements:\n"
        "  - id: app-x\n"
        "    type: ApplicationComponent\n"
        "    name: App X\n"
        "    owner: team@example.test\n"
        "    lastReviewed: 2026-07-20\n"
        "    assumed: true\n"
        "    rationale: test\n"
        "  - id: req-old\n"
        "    type: Requirement\n"
        "    name: Stale Obligation\n"
        "    owner: team@example.test\n"
        "    lastReviewed: 2020-01-01\n"
        "    appliesTo: [app-x]\n"
        "    assumed: true\n"
        "    rationale: test\n",
        encoding="utf-8",
        newline="\n",
    )
    (repo / "governance-log" / "decisions" / "adr-old.yaml").write_text(
        "id: adr-old\ntitle: Superseded Choice\nstatus: superseded\ndate: 2025-01-01\n"
        "context: x\ndecision: Old\nrationale: Old\nrelatedElements: [app-x]\n",
        encoding="utf-8",
        newline="\n",
    )
    pack = contextpack.build(repo, scope="app-x", today=TODAY)
    assert "Superseded Choice" not in pack.markdown
    assert "Freshness warning" in pack.markdown and "req-old" in pack.markdown


def test_query_show_standards_applies_to_and_protects_hop(example_root):
    res = query.run(example_root, start="app-erp-core", hops=1, show=["standards", "appliesTo", "hop"])
    for item in res["results"]:
        assert isinstance(item["hop"], int)
        assert "standards" in item and "appliesTo" in item


# --------------------------------------------------------------- Wave 3 P1 core fixes


def test_intake_counts_star_bullets_but_skips_bold_headers(tmp_path):
    repo = _make_repo(tmp_path)
    (repo / "facts" / "sources" / "notes.md").write_text(
        "# Notes\n\n"
        "**Date:** 2026-07-01 and metadata that should be skipped here.\n\n"
        "* The billing service runs on PostgreSQL sixteen in production today.\n",
        encoding="utf-8",
        newline="\n",
    )
    cov = intake.coverage(repo)
    assert cov.sentences == 1
    assert "billing service" in cov.files[0].uncovered[0].text


def test_tabular_distinguishes_plain_utf8_from_utf8_bom(tmp_path):
    plain = tmp_path / "plain.csv"
    plain.write_bytes("A,B\n1,2\n".encode("utf-8"))
    bom = tmp_path / "bom.csv"
    bom.write_bytes("A,B\n1,2\n".encode("utf-8-sig"))
    assert tabular.convert(plain, tmp_path / "plain.md").encoding == "utf-8"
    assert tabular.convert(bom, tmp_path / "bom.md").encoding == "utf-8-sig"


def test_score_two_pass_elements_and_no_fallback_for_fabricated_facts(tmp_path):
    # Two-pass elements: earlier gold element must NOT steal exact match of later gold element.
    gold_model = dsl.Model(root=tmp_path, zone="approved", config={})
    cand_model = dsl.Model(root=tmp_path, zone="approved", config={})
    gold_model.elements["a-first"] = dsl.Element(id="a-first", type="ApplicationInterface", name="Billing")
    gold_model.elements["z-second"] = dsl.Element(id="z-second", type="ApplicationService", name="Billing")
    cand_model.elements["c-only"] = dsl.Element(id="c-only", type="ApplicationService", name="Billing")

    elem_score, mapping = score._score_elements(gold_model, cand_model, {})
    assert mapping == {"z-second": "c-only"}, "exact (type, name) match must win over earlier half-credit match"
    assert elem_score.matched == 1.0 and elem_score.partial == 0

    # Fabricated candidate facts (no locatable spans) must score 0, never fallback_similarity.
    clinic = REPO_ROOT / "eval" / "golden" / "clinic"
    cand = tmp_path / "fab"
    shutil.copytree(clinic, cand)
    reg_file = cand / "facts" / "register" / "interview-clinic.yaml"
    data = yaml.safe_load(reg_file.read_text(encoding="utf-8"))
    for fact in data["facts"]:
        fact["provenance"] = [{"file": "facts/sources/interview-clinic-2026-07-01.md", "quote": "completely fabricated quote"}]
    reg_file.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8", newline="\n")
    rep = score.score(cand, clinic)
    assert rep.categories["facts"].f1 == 0.0


def test_redact_nfc_matching_and_refuses_in_place(tmp_path):
    src = tmp_path / "src.md"
    # Decomposed NFD 'e' + combining acute accent in source; composed NFC in map.
    src.write_text("Owner: " + unicodedata.normalize("NFD", "José") + "\n", encoding="utf-8")
    mp = tmp_path / "map.yaml"
    mp.write_text("replacements:\n  - find: José\n    replace: '[owner]'\n", encoding="utf-8")
    with pytest.raises(redact.RedactError, match="in place"):
        redact.redact(src, mp, src, overwrite=True)
    out = tmp_path / "out.md"
    rep = redact.redact(src, mp, out)
    assert rep.replacements == 1 and "[owner]" in out.read_text(encoding="utf-8")


def test_aoef_unique_property_definition_ids_on_slug_collision(tmp_path):
    repo = _make_repo(tmp_path)
    (repo / "model" / "approved" / "p.yaml").write_text(
        "elements:\n"
        "  - id: app-1\n"
        "    type: ApplicationComponent\n"
        "    name: App One\n"
        "    owner: ea@example.test\n"
        "    lastReviewed: 2026-07-01\n"
        "    properties:\n"
        "      custom-key: one\n"
        "      custom_key: two\n"
        "    assumed: true\n"
        "    rationale: test\n",
        encoding="utf-8",
        newline="\n",
    )
    res = aoef.compile_model(repo, zone="approved", out=tmp_path / "m.xml")
    assert not res.schema_errors, res.schema_errors


def test_docgen_escapes_pipes_localizes_unreviewed_and_uses_gov_date_fallback(tmp_path):
    repo = _make_repo(tmp_path)
    (repo / "model" / "approved" / "m.yaml").write_text(
        "elements:\n"
        "  - id: app-1\n"
        "    type: ApplicationComponent\n"
        "    name: App One\n"
        "    owner: ea@example.test\n"
        "    standards: [std-old]\n"
        "    properties:\n"
        "      hosting: cloud | hybrid\n"
        "    assumed: true\n"
        "    rationale: test\n",
        encoding="utf-8",
        newline="\n",
    )
    (repo / "standards" / "std-old.yaml").write_text(
        "id: std-old\nname: Old Std\ntype: organisational\nlifecycle: retired\nowner: ea@example.test\n",
        encoding="utf-8",
        newline="\n",
    )
    (repo / "governance-log" / "dispensations" / "disp-exp.yaml").write_text(
        "id: disp-exp\ntitle: Expired\nwaives:\n  standard: std-old\nappliesTo: [app-1]\n"
        "rationale: old\ngrantedBy: board@example.test\ngranted: 2025-01-01\nexpires: 2025-06-01\nstatus: open\n",
        encoding="utf-8",
        newline="\n",
    )
    (repo / "governance-log" / "decisions" / "adr-1.yaml").write_text(
        "id: adr-1\ntitle: Later ADR\nstatus: accepted\ndate: 2026-07-01\n"
        "context: x\ndecision: y\nrationale: z\nrelatedElements: [app-1]\n",
        encoding="utf-8",
        newline="\n",
    )
    model, _d, _c = dsl.load(repo, "approved")
    md_pl = docgen.build_markdown(model, lang="pl")
    assert "nieprzeglądany" in md_pl
    assert r"cloud \| hybrid" in md_pl
    # Because governance has a 2026-07-01 record, the 2025-06-01 dispensation is expired (not masked by date.min!).
    assert "STD002" in md_pl
