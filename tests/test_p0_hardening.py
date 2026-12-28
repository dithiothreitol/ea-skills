"""Regression tests for P0 integrity, security, parser, regulatory, and portability fixes."""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from easkills import (
    aoef,
    check,
    cli,
    cost,
    derive,
    dsl,
    export as export_mod,
    facts,
    gdpr,
    govern,
    importer,
    oracle,
    promote,
    reference,
    render,
    scaffold,
    serve,
    validate,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2026, 8, 1)
SIGNED = {"approved_by": "board@example.test", "as_of": "2026-08-01"}


def _load_hook(name: str):
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / "hooks" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def example_copy(tmp_path, example_root) -> Path:
    target = tmp_path / "repo"
    shutil.copytree(example_root, target)
    (target / "model" / "staging").mkdir(exist_ok=True)
    return target


# ------------------------------------------------ staging / promote / importer integrity


def test_cross_filename_id_update_is_blocked_by_promotion_gate(example_copy):
    """Staging a duplicate approved id in a different filename must fail promotion with ID001,
    otherwise promote moves it beside the approved file and corrupts model/approved/."""
    (example_copy / "model" / "staging" / "delta.yaml").write_text(
        """\
elements:
  - id: app-wms
    type: ApplicationComponent
    name: Warehouse Management System
    owner: logistics-it@aurorafoods.example
    lastReviewed: 2026-07-31
    provenance:
      - fact: fact-wms-role
""",
        encoding="utf-8",
    )
    # Drafting overlay still allows previewing a delta,
    assert validate.validate(example_copy, zone="staging", today=TODAY).ok
    # but promotion refuses to create two approved files carrying app-wms.
    result = promote.promote(example_copy, today=TODAY, **SIGNED)
    assert not result.ok
    assert any(f.code == "ID001" and f.concept == "app-wms" for f in result.report.errors), result.report.render()
    assert not result.moved
    assert validate.validate(example_copy, zone="approved", today=TODAY).ok


def test_duplicate_file_argument_in_promote_never_destroys_approved_file(example_copy):
    approved = example_copy / "model" / "approved" / "application.yaml"
    original = approved.read_text(encoding="utf-8")
    staged = example_copy / "model" / "staging" / "application.yaml"
    staged.write_text(original.replace("Holds no stock data", "Holds no live stock data"), encoding="utf-8")

    result = promote.promote(
        example_copy,
        files=[Path("model/staging/application.yaml"), Path("model/staging/application.yaml")],
        today=TODAY,
        **SIGNED,
    )
    assert result.ok and result.moved, result.report.render()
    assert "Holds no live stock data" in approved.read_text(encoding="utf-8")
    assert validate.validate(example_copy, zone="approved", today=TODAY).ok


def test_promote_rejects_non_yaml_staging_file(example_copy):
    bad = example_copy / "model" / "staging" / "notes.txt"
    bad.write_text("not yaml\n", encoding="utf-8")
    with pytest.raises(promote.PromoteError, match="lowercase .yaml or .yml"):
        promote.promote(example_copy, files=[Path("model/staging/notes.txt")], today=TODAY, **SIGNED)


def test_import_refuses_to_shadow_existing_approved_layer_files(example_copy, tmp_path):
    xml_path = tmp_path / "exported.xml"
    assert aoef.compile_model(example_copy, out=xml_path).ok
    with pytest.raises(importer.ImportRefusal, match="already exists in model/approved/"):
        importer.import_exchange(example_copy, xml_path)
    # Explicit --out beside approved content is still permitted.
    explicit = example_copy / "model" / "staging" / "imported-legacy.yaml"
    report = importer.import_exchange(example_copy, xml_path, out=explicit)
    assert explicit.is_file() and report.elements > 0


def test_import_preserves_view_prefixed_element_slugs_and_applies_to(tmp_path):
    xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<model xmlns="http://www.opengroup.org/xsd/archimate/3.0/"
       xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" identifier="id-model">
  <name>View Prefix Test</name>
  <elements>
    <element identifier="id-view-payments" xsi:type="ApplicationComponent">
      <name>View Payments</name>
    </element>
    <element identifier="id-req-audit" xsi:type="Requirement">
      <name>Audit Payments</name>
      <properties>
        <property propertyDefinitionRef="propid-appliesto"><value>view-payments</value></property>
      </properties>
    </element>
  </elements>
  <propertyDefinitions>
    <propertyDefinition identifier="propid-appliesto" type="string"><name>appliesTo</name></propertyDefinition>
  </propertyDefinitions>
</model>
"""
    source = tmp_path / "view-prefix.xml"
    source.write_bytes(xml)
    importer.import_exchange(tmp_path, source, ids="identifiers")
    model, _docs, _cfg = dsl.load(tmp_path, "staging")
    assert "view-payments" in model.elements
    assert model.elements["req-audit"].applies_to == ["view-payments"]


def test_xml_parsers_do_not_expand_dtd_entities(tmp_path):
    xxe = b"""<?xml version="1.0"?>
<!DOCTYPE model [<!ENTITY bomb "EXPANDED_SECRET">]>
<model xmlns="http://www.opengroup.org/xsd/archimate/3.0/"
       xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" identifier="id-model">
  <elements>
    <element identifier="id-app" xsi:type="ApplicationComponent"><name>&bomb;</name></element>
  </elements>
</model>
"""
    source = tmp_path / "dtd.xml"
    source.write_bytes(xxe)
    importer.import_exchange(tmp_path, source, ids="identifiers")
    model, _docs, _cfg = dsl.load(tmp_path, "staging")
    assert "EXPANDED_SECRET" not in model.elements["app"].name


# --------------------------------------------------------- core validators & robustness


def test_corrupt_ea_config_fails_validate_doctor_and_cli(tmp_path, capsys):
    (tmp_path / "ea.config.yaml").write_text("name: [unclosed\n", encoding="utf-8")
    (tmp_path / "model" / "approved").mkdir(parents=True)
    report = validate.validate(tmp_path, zone="approved", today=TODAY)
    assert not report.ok
    assert any(f.code == "SCHEMA002" for f in report.errors)
    assert any(c.name == "toolingVersion" and c.status == "fail" for c in scaffold.doctor(tmp_path))
    assert cli.main(["kpi", "--root", str(tmp_path), "--as-of", "2026-08-01"]) == 1
    assert "cannot read ea.config.yaml" in capsys.readouterr().out


def test_duplicate_yaml_keys_are_rejected_as_schema000(tmp_path):
    (tmp_path / "ea.config.yaml").write_text("name: Dup Test\n", encoding="utf-8")
    approved = tmp_path / "model" / "approved"
    approved.mkdir(parents=True)
    (approved / "dup.yaml").write_text(
        """\
elements:
  - id: app-one
    type: ApplicationComponent
    name: App One
    owner: a@example.test
    lastReviewed: 2026-07-01
    assumed: true
    rationale: First block.
elements:
  - id: app-two
    type: ApplicationComponent
    name: App Two
    owner: a@example.test
    lastReviewed: 2026-07-01
    assumed: true
    rationale: Second block.
""",
        encoding="utf-8",
    )
    report = validate.validate(tmp_path, zone="approved", today=TODAY)
    assert any(f.code == "SCHEMA000" and "duplicate key" in f.message for f in report.errors)


def test_dispensation_is_open_fails_closed_on_invalid_status():
    disp = govern.Dispensation(id="d1", status="close", expires="2099-01-01")
    assert not disp.is_open(TODAY)
    assert not govern.Dispensation(id="d2", status="revoked", expires="2099-01-01").is_open(TODAY)
    assert govern.Dispensation(id="d3", status="open", expires="2099-01-01").is_open(TODAY)


def test_malformed_yaml_shapes_and_non_finite_floats_never_crash_gates(tmp_path):
    (tmp_path / "ea.config.yaml").write_text(
        "name: Bad\nstalenessDays: .inf\nquoteMatchThreshold: .nan\ncostModel:\n  currency: EUR\n  eolElement: .nan\n",
        encoding="utf-8",
    )
    approved = tmp_path / "model" / "approved"
    approved.mkdir(parents=True)
    (approved / "bad.yaml").write_text(
        """\
elements:
  - id: app-bad
    type: ApplicationComponent
    name: Bad App
    appliesTo: 123
    properties:
      1: [nested]
      a: [nested]
    provenance:
      - file: "foo\\x00bar.md"
        quote: "hello"
views:
  - id: v1
    name: V1
    include: [app-bad]
    layout:
      order: 123
""",
        encoding="utf-8",
    )
    from easkills import reports

    report = validate.validate(tmp_path, zone="approved", today=TODAY)
    assert not report.ok
    assert any(f.code == "SCHEMA002" for f in report.errors)
    assert any(f.code == "PROV008" for f in report.errors)
    debt_report = reports.debt(tmp_path, today=TODAY)
    assert debt_report["cost"] is not None

    # Non-iterable facts/entities/questions and infinite slaDays
    (tmp_path / "facts" / "register").mkdir(parents=True)
    (tmp_path / "facts" / "register" / "bad.yaml").write_text("facts: 123\n", encoding="utf-8")
    (tmp_path / "facts" / "entities.yaml").write_text("entities: 123\n", encoding="utf-8")
    (tmp_path / "facts" / "questions").mkdir(parents=True)
    (tmp_path / "facts" / "questions" / "q.yaml").write_text("questions: 123\n", encoding="utf-8")
    freport = facts.validate_facts(tmp_path)
    assert not freport.ok

    (tmp_path / "services").mkdir()
    (tmp_path / "services" / "s.yaml").write_text(
        "id: s1\nname: Svc\ndescription: D\nfulfilledBy: x\nowner: a@b\nslaDays: .inf\nlifecycle: active\n",
        encoding="utf-8",
    )
    greport = govern.validate_governance(tmp_path, today=TODAY)
    assert not greport.ok


def test_quote_match_handles_stride_misalignment_and_tail_window():
    quote = validate._normalize("The warehouse management system dispatches orders every fifteen minutes daily")
    typo = validate._normalize("The warehouse management system dispatches order every fifteen minutes daily")
    for pad in range(0, 25):
        haystack = ("x" * pad) + " " + typo + " " + ("y" * 40)
        assert validate._quote_match(haystack, quote, 0.90) == "approx", f"missed at pad={pad}"
    # At the exact tail of the source (missed when (len - span) % step != 0).
    tail_quote = validate._normalize("The ERP core holds master order records now")
    tail_typo = validate._normalize("The ERP core holds master order record now")
    tail_haystack = ("prefix text " * 5) + tail_typo
    assert validate._quote_match(tail_haystack, tail_quote, 0.90) == "approx"


def test_oracle_verify_checksums_rejects_truncated_pin_file(tmp_path, monkeypatch):
    pins = tmp_path / "SHA256SUMS"
    pins.write_text("", encoding="utf-8")
    monkeypatch.setattr(oracle, "CHECKSUMS", pins)
    failed = oracle.failed_checksums()
    assert len(failed) == len(oracle.REQUIRED_ORACLE_FILES)


def test_derive_closure_caps_edges_without_quadratic_blowup(tmp_path):
    model = dsl.Model(root=tmp_path, zone="approved", config={})
    model.elements["hub"] = dsl.Element(id="hub", type="ApplicationComponent", name="Hub")
    for i in range(70):
        src = f"src-{i}"
        dst = f"dst-{i}"
        model.elements[src] = dsl.Element(id=src, type="ApplicationComponent", name=src)
        model.elements[dst] = dsl.Element(id=dst, type="ApplicationComponent", name=dst)
        model.relationships[f"r-in-{i}"] = dsl.Relationship(
            id=f"r-in-{i}", type="Serving", name="", source=src, target="hub"
        )
        model.relationships[f"r-out-{i}"] = dsl.Relationship(
            id=f"r-out-{i}", type="Serving", name="", source="hub", target=dst
        )
    closure = derive.closure(model)
    assert len(closure) <= derive.MAX_CLOSURE_EDGES


# ----------------------------------------------------------- hooks, MCP & Windows


def test_guard_blocks_case_variants_symlinks_and_promote_bypasses(tmp_path):
    guard = _load_hook("guard_approved")
    repo = tmp_path / "arch"
    (repo / "ea.config.yaml").parent.mkdir(parents=True)
    (repo / "ea.config.yaml").write_text("name: Arch\n", encoding="utf-8")
    (repo / "model" / "approved").mkdir(parents=True)
    (repo / "governance-log" / "approvals").mkdir(parents=True)

    # Case-insensitive bypasses on exact edit tools
    assert guard.decide({"tool_name": "Write", "tool_input": {"file_path": str(repo / "Model" / "Approved" / "a.yaml")}, "cwd": str(repo)})
    assert guard.decide({"tool_name": "Edit", "tool_input": {"file_path": str(repo / "governance-log" / "Approvals" / "fake.yaml")}, "cwd": str(repo)})

    # Quoted promote, & + --dry-run, $(...) + --dry-run, and repeated --root
    for cmd in (
        'easkills "promote" --root . --approved-by a --as-of 2026-08-01',
        "easkills 'promote' --root . --approved-by a --as-of 2026-08-01",
        "easkills promote --dry-run --root . & easkills promote --root . --approved-by a --as-of 2026-08-01",
        "easkills promote --help $(easkills promote --root . --approved-by a --as-of 2026-08-01)",
        f"easkills promote --root {REPO_ROOT} --root {repo} --approved-by a --as-of 2026-08-01",
    ):
        assert guard.promotion({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(repo)}), cmd

    # PowerShell Copy-Item -Path src dst and POSIX cp -t / no-space redirect / git -C
    assert guard.decide({"tool_name": "PowerShell", "tool_input": {"command": "Copy-Item -Path model/staging/a.yaml model/approved/a.yaml"}, "cwd": str(repo)})
    assert guard.decide({"tool_name": "Bash", "tool_input": {"command": "cp -t model/approved/ model/staging/a.yaml"}, "cwd": str(repo)})
    assert guard.decide({"tool_name": "Bash", "tool_input": {"command": "echo x>model/approved/a.yaml"}, "cwd": str(repo)})
    assert guard.decide({"tool_name": "Bash", "tool_input": {"command": "git -C . mv model/staging/a.yaml model/approved/a.yaml"}, "cwd": str(repo)})

    # Symlink to approved/ when OS allows symlink creation
    link = repo / "shortcut"
    try:
        link.symlink_to(repo / "model" / "approved", target_is_directory=True)
    except OSError:
        pass
    else:
        assert guard.decide({"tool_name": "Write", "tool_input": {"file_path": str(link / "a.yaml")}, "cwd": str(repo)})


def test_run_gate_matches_case_variants(tmp_path):
    run_gate = _load_hook("run_gate")
    (tmp_path / "ea.config.yaml").write_text("name: Arch\n", encoding="utf-8")
    hit = run_gate.gate_for(tmp_path / "Model" / "Staging" / "App.YAML")
    assert hit is not None and hit[1] == "validate --zone staging"


def test_mcp_server_catches_resource_errors_and_enforces_tooling_version(tmp_path, monkeypatch, capsys):
    server = serve.Server(tmp_path)
    server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}})

    def boom(*_args, **_kwargs):
        raise OSError("disk read failed")

    monkeypatch.setattr(dsl, "load", boom)
    reply = server.handle({"jsonrpc": "2.0", "id": 2, "method": "resources/list"})
    assert reply["error"]["code"] == serve.INTERNAL_ERROR

    assert server.handle({"jsonrpc": "2.0", "id": None, "method": "ping"})["error"]["code"] == serve.INVALID_REQUEST
    assert server.handle({"jsonrpc": "2.0", "id": 3, "method": "ping", "params": []})["error"]["code"] == serve.INVALID_PARAMS

    # serve without --root checks toolingVersion of default_root()
    (tmp_path / "ea.config.yaml").write_text('name: Future\ntoolingVersion: "99.0.0"\n', encoding="utf-8")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    assert cli.main(["serve"]) == 1
    assert "99.0.0" in capsys.readouterr().out


@pytest.mark.skipif(sys.platform != "win32", reason="Windows .cmd wrapper")
def test_windows_cmd_wrapper_runs_cli_and_isolates_cwd(tmp_path):
    (tmp_path / "yaml.py").write_text("raise SystemExit('planted module executed')\n", encoding="utf-8")
    env = {**os.environ, "EASKILLS_PYTHON": sys.executable}
    done = subprocess.run(
        ["cmd", "/c", str(REPO_ROOT / "bin" / "easkills.cmd"), "oracle-info"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        cwd=str(tmp_path),
    )
    assert done.returncode == 0, done.stderr
    assert "ArchiMate version" in done.stdout


# ----------------------------------------- check, render, export, gdpr, cli, doctor, legal


def test_check_handles_pom_comments_poetry_lists_purl_and_git_requirements(tmp_path):
    (tmp_path / "pom.xml").write_text(
        """<?xml version="1.0"?>
<project>
  <!-- top comment -->
  <dependencies>
    <!-- dep comment -->
    <dependency>
      <!-- inner comment -->
      <groupId>org.postgresql</groupId>
      <artifactId>postgresql</artifactId>
      <version>42.7.3</version>
    </dependency>
  </dependencies>
</project>
""",
        encoding="utf-8",
    )
    (tmp_path / "pyproject.toml").write_text(
        '[tool.poetry.dependencies]\npython = "^3.11"\ntorch = [{version = "^2.0", markers = "sys_platform == \'linux\'"}]\n',
        encoding="utf-8",
    )
    (tmp_path / "requirements.txt").write_text(
        "git+https://github.com/org/repo.git\nhttps://example.com/pkg-1.0.whl\npyyaml>=6.0\n",
        encoding="utf-8",
    )
    deps, errors, manifests = check.read_dependencies(tmp_path)
    assert errors == [] and manifests == 3
    names = {d.name for d in deps}
    assert "org.postgresql:postgresql" in names
    assert "torch" in names
    assert "pyyaml" in names
    assert "git" not in names and "https" not in names

    assert check.purl_key("pkg:npm/%40angular/core@17.0.0") == "pkg:npm/@angular/core"
    assert check.purl_key("pkg:pypi/typing_extensions@4.12.0") == "pkg:pypi/typing-extensions"
    assert check.purl_key("@scope-only") == "@scope-only"


def test_render_rejects_heatmap_path_traversal(example_copy, tmp_path):
    with pytest.raises(render.RenderError, match="invalid --heatmap"):
        render.render_all(example_copy, out_dir=tmp_path / "views", heatmap="../../evil")


def test_export_quotes_mermaid_frontmatter_escapes_html_and_honours_and_junction(tmp_path):
    model = dsl.Model(root=tmp_path, zone="approved", config={})
    model.elements["j1"] = dsl.Element(id="j1", type="Junction", name="Join", properties={"junctionType": "and"})
    model.elements["a1"] = dsl.Element(id="a1", type="ApplicationComponent", name="App <A> & \"B\"")
    view = dsl.View(id="v1", name='Orders: "Target" State', include=["j1", "a1"])
    model.views["v1"] = view

    puml = export_mod.plantuml(model, view)
    assert "Junction_And(" in puml

    mmd = export_mod.mermaid(model, view)
    assert 'title: "Orders: \\"Target\\" State"' in mmd
    assert "&lt;A&gt;" in mmd and "<A>" not in mmd


def test_gdpr_unknown_enum_does_not_crash_and_personal_none_keeps_categories_gap(tmp_path):
    (tmp_path / "ea.config.yaml").write_text("name: GDPR Test\n", encoding="utf-8")
    approved = tmp_path / "model" / "approved"
    approved.mkdir(parents=True)
    (approved / "app.yaml").write_text(
        """\
elements:
  - id: app-p
    type: ApplicationComponent
    name: Processor App
    owner: dpo@example.test
    lastReviewed: 2026-07-01
    assumed: true
    rationale: Test.
    properties:
      regulatoryScope: gdpr
      personalData: none
      gdprLawfulBasis: custom-typo
""",
        encoding="utf-8",
    )
    reg = gdpr.build(tmp_path, today=TODAY)
    md = gdpr.markdown(reg, lang="en")
    assert "custom-typo" in md
    assert any(g["field"] == gdpr.CATEGORIES and "app-p" in g["elements"] for g in reg.gaps)


def test_cli_invalid_as_of_exits_cleanly_without_traceback(example_root, capsys):
    assert cli.main(["kpi", "--root", str(example_root), "--as-of", "2026-02-31"]) == 1
    assert "--as-of must be a real date" in capsys.readouterr().out


def test_doctor_fails_on_nonexistent_root_and_deleted_sealed_files(example_copy, tmp_path):
    assert any(c.status == "fail" for c in scaffold.doctor(tmp_path / "does-not-exist"))
    for p in (example_copy / "model" / "approved").glob("*.yaml"):
        p.unlink()
    checks = {c.name: c for c in scaffold.doctor(example_copy)}
    assert checks["seal"].status == "fail"


def test_legal_and_repeal_notices_are_present():
    fonts = REPO_ROOT / "docs" / "karuzela" / "fonts"
    for name in ("OFL-Fraunces.txt", "OFL-Inter.txt", "OFL-IBM-Plex-Mono.txt"):
        assert (fonts / name).is_file()
        assert "SIL OPEN FONT LICENSE Version 1.1" in (fonts / name).read_text(encoding="utf-8")
    knf_dir = REPO_ROOT / "references" / "knf-rek-d-2013"
    assert reference.failed_checksums(knf_dir) == []
    assert "REPEALED" in (knf_dir / "NOTICE.md").read_text(encoding="utf-8")
