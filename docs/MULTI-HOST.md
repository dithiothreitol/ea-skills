# Using `ea-skills` across AI agent hosts (Multi-host guide)

The deterministic core (`easkills`), its 28 agent skills (`skills/*/SKILL.md`), the
approval seal (`APR001`–`APR003`), the host-agnostic git `pre-commit` hook, and the
read-only MCP server (`easkills serve`) work across **any** agent runtime or IDE —
not only Claude Code.

## 1. Install the `easkills` command (works in every shell & OS)

From a clone of this repository:

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e .        # Windows (puts easkills.exe on venv PATH)
# .venv/bin/python -m pip install -e .          # macOS / Linux
```

Native wrappers are also available directly in `bin/` without installing a wheel:
- POSIX / Git Bash / macOS / Linux: `bin/easkills`
- Windows Command Prompt / PowerShell: `bin/easkills.cmd` and `bin/easkills.ps1`

Verify installation from inside your architecture repository:

```bash
easkills doctor --root .
```

## 2. Enforce the approved zone & gates on *every* host

Claude Code enforces the approved-zone guard and post-write gates via plugin hooks
(`hooks/hooks.json`). Other hosts (Antigravity, Cursor, Codex, Gemini CLI, GitHub
Copilot) do not load Claude Code hooks — so install the **host-agnostic git
`pre-commit` hook** in your architecture repository:

```bash
easkills install-git-hooks --root .
```

On every `git commit`, regardless of which editor or agent edited the files, the hook:
1. Blocks direct unsealed edits to `model/approved/` or `governance-log/approvals/`
   unless sealed via `easkills promote` (`APR001`–`APR003`).
2. Runs `validate-facts` on staged `facts/` changes, `validate --zone staging` on staged
   `model/staging/` changes, and `validate-gov` on staged `standards/`, `governance-log/`,
   and `services/` changes.

## 3. Connect the read-only MCP server (`easkills serve`)

`easkills serve --root <path-to-ea-repo>` speaks standard MCP over stdio (revisions
`2024-11-05` through `2025-11-25`) and requires **no `sh` binary** when invoked via
`easkills` or `python -m easkills`:

### Antigravity / Cursor (`.cursor/mcp.json`) / Codex / Gemini CLI

```json
{
  "mcpServers": {
    "easkills": {
      "command": "python",
      "args": ["-m", "easkills", "serve", "--root", "/absolute/path/to/your-ea-repo"]
    }
  }
}
```

Or using the editable-installed console entry point (`pip install -e .`):

```json
{
  "mcpServers": {
    "easkills": {
      "command": "easkills",
      "args": ["serve", "--root", "/absolute/path/to/your-ea-repo"]
    }
  }
}
```

You can also pass the repository via the `EASKILLS_ROOT` (or `CLAUDE_PROJECT_DIR`)
environment variable instead of `--root`.

## 4. Load the 28 skills (`skills/*/SKILL.md`)

All 28 skills follow the `SKILL.md` markdown + YAML frontmatter convention:

| Host | How to make the skills available | Enforcement layer |
|---|---|---|
| **Claude Code** | `/plugin marketplace add dithiothreitol/ea-skills` then `/plugin install ea-skills@ea-skills` | Plugin hooks (`PreToolUse`, `PostToolUse`, `Stop`) + `APR*` seal + CI |
| **Antigravity** | Add `skills/` to workspace or user skills path (or package via `/plugin`) | `easkills install-git-hooks` + `APR*` seal + CI |
| **Cursor** | Reference `skills/*/SKILL.md` from `.cursor/rules/` or load via MCP + `AGENTS.md` | `easkills install-git-hooks` + `APR*` seal + CI |
| **Codex / Gemini CLI / Copilot** | Point `AGENTS.md` / `GEMINI.md` / `.github/copilot-instructions.md` at `skills/ea-run/SKILL.md` and `easkills` CLI | `easkills install-git-hooks` + `APR*` seal + CI |

> **Note on `ea-approve` outside Claude Code:** `disable-model-invocation: true` in
> `skills/ea-approve/SKILL.md` is enforced by Claude Code; on other hosts, enforce the
> human sign-off boundary via `easkills install-git-hooks`, GitHub `CODEOWNERS` on
> `model/approved/` and `governance-log/approvals/`, and branch protection on `main`.
