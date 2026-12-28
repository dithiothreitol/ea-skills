"""Host-agnostic git ``pre-commit`` hook for architecture repositories (multi-host D1).

Claude Code's plugin hooks guard ``model/approved/`` and run gates during a session, but
any human editor or alternative agent host (Antigravity, Cursor, Codex, Gemini CLI,
GitHub Copilot) edits the same git repository without Claude Code hooks. Installing a
standard git ``pre-commit`` hook puts the exact same seal and gate checks directly on the
commit boundary across every host and operating system.
"""

from __future__ import annotations

import os
import stat
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from . import dsl, facts as facts_mod, govern, seal, ui, validate as validate_mod

HOOK_MARKER = "# ea-skills pre-commit hook"


class GitHookError(RuntimeError):
    pass


@dataclass
class HookRunResult:
    ok: bool
    checked: list[str] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)


def _git_dir(root: Path) -> Path:
    done = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--git-dir"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
    )
    if done.returncode != 0:
        raise GitHookError(f"{root} is not a git repository (`git init` first)")
    raw = done.stdout.strip()
    candidate = Path(raw)
    return candidate if candidate.is_absolute() else (root / candidate).resolve()


def _staged_files(root: Path) -> list[str]:
    done = subprocess.run(
        ["git", "-C", str(root), "diff", "--cached", "--name-only", "-z", "--diff-filter=ACMRD"],
        capture_output=True,
        timeout=15,
    )
    if done.returncode != 0:
        stderr = done.stderr.decode("utf-8", errors="replace").strip()
        raise GitHookError(f"cannot inspect staged files: {stderr}")
    return [entry.decode("utf-8", errors="replace").replace("\\", "/") for entry in done.stdout.split(b"\x00") if entry]


def _hook_script() -> str:
    return (
        "#!/bin/sh\n"
        f"{HOOK_MARKER}\n"
        "# Installed by `easkills install-git-hooks` -- runs the ea-skills seal and gate\n"
        "# checks on staged changes regardless of which editor or AI agent made them.\n"
        "set -e\n"
        'ROOT=$(git rev-parse --show-toplevel)\n'
        'if [ -n "${EASKILLS_PYTHON:-}" ]; then\n'
        '  exec "$EASKILLS_PYTHON" -m easkills.githooks --root "$ROOT"\n'
        "fi\n"
        'if [ -n "${VIRTUAL_ENV:-}" ]; then\n'
        '  [ -x "$VIRTUAL_ENV/Scripts/python.exe" ] && exec "$VIRTUAL_ENV/Scripts/python.exe" -m easkills.githooks --root "$ROOT"\n'
        '  [ -x "$VIRTUAL_ENV/bin/python" ] && exec "$VIRTUAL_ENV/bin/python" -m easkills.githooks --root "$ROOT"\n'
        "fi\n"
        "for py in python3 python; do\n"
        '  if "$py" -c "import easkills.githooks" >/dev/null 2>&1; then\n'
        '    exec "$py" -m easkills.githooks --root "$ROOT"\n'
        "  fi\n"
        "done\n"
        'echo "ea-skills pre-commit: Python with ea-skills not found (install with pip install -e . or set EASKILLS_PYTHON)" >&2\n'
        "exit 1\n"
    )


def install(root: Path, *, force: bool = False) -> Path:
    """Install the host-agnostic ``pre-commit`` hook into ``root``'s git directory."""
    resolved = root.resolve()
    if not (resolved / dsl.CONFIG_FILENAME).is_file():
        raise GitHookError(
            f"{resolved} has no {dsl.CONFIG_FILENAME} -- run `easkills install-git-hooks` inside an architecture repository"
        )
    hooks_dir = _git_dir(resolved) / "hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    target = hooks_dir / "pre-commit"
    if target.exists():
        existing = target.read_text(encoding="utf-8", errors="replace")
        if HOOK_MARKER not in existing and not force:
            raise GitHookError(
                f"{target} already exists and was not installed by ea-skills; re-run with --force to replace it"
            )
    target.write_text(_hook_script(), encoding="utf-8", newline="\n")
    try:
        mode = target.stat().st_mode
        target.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    except OSError:
        pass
    return target


def run_pre_commit(root: Path, staged_paths: list[str] | None = None) -> HookRunResult:
    """Validate staged governed files and enforce the approved-zone seal before commit."""
    resolved = root.resolve()
    paths = [p.replace("\\", "/") for p in (staged_paths if staged_paths is not None else _staged_files(resolved))]
    if not paths:
        return HookRunResult(ok=True)

    lowered = [p.lower() for p in paths]
    needs_seal = any(
        p.startswith("model/approved/") or p.startswith("governance-log/approvals/") for p in lowered
    )
    needs_facts = any(p.startswith("facts/") for p in lowered)
    needs_staging = any(p.startswith("model/staging/") for p in lowered)
    needs_gov = any(
        p.startswith(("standards/", "governance-log/", "services/")) for p in lowered
    )
    needs_config = any(p == dsl.CONFIG_FILENAME.lower() for p in lowered)

    checked: list[str] = []
    messages: list[str] = []
    ok = True

    if needs_seal or needs_config:
        checked.append("validate (approved + seal)")
        report = validate_mod.validate(resolved, zone="approved")
        if not report.ok:
            ok = False
            messages.append(report.render())
        elif needs_seal and not seal.record_files(resolved) and seal.approved_files(resolved):
            ok = False
            messages.append(
                "ERROR   APR001  model/approved/ is staged without an approval record -- promote "
                "through `easkills promote --approved-by <who> --as-of <date>` (or seal existing "
                "content once with `--seal-existing`) rather than editing model/approved/ directly."
            )

    if needs_facts:
        checked.append("validate-facts")
        freport = facts_mod.validate_facts(resolved)
        if not freport.ok:
            ok = False
            messages.append(freport.render())

    if needs_staging:
        checked.append("validate --zone staging")
        sreport = validate_mod.validate(resolved, zone="staging")
        if not sreport.ok:
            ok = False
            messages.append(sreport.render())

    if needs_gov:
        checked.append("validate-gov")
        greport = govern.validate_governance(resolved)
        if not greport.ok:
            ok = False
            messages.append(greport.render())

    return HookRunResult(ok=ok, checked=checked, messages=messages)


def _main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="python -m easkills.githooks")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args(argv)
    try:
        result = run_pre_commit(args.root)
    except GitHookError as exc:
        print(ui.red(f"ERROR  {exc}"), file=sys.stderr)
        return 1
    if not result.ok:
        for block in result.messages:
            print(block, file=sys.stderr)
        return 1
    if result.checked:
        print(f"ea-skills pre-commit: PASS ({', '.join(result.checked)})")
    return 0


if __name__ == "__main__":
    sys.exit(_main())
