# README launch-readiness audit

- **Date:** 2026-12-06
- **Version audited:** engrim 1.4.11 (commit `e041da0` plus README fixes in `80379d6`)
- **Platform:** Linux x86_64, Python 3.12.3

## Method

- Fresh virtualenv (`python3 -m venv --without-pip`; this host has no `ensurepip`, so pip was driven with `pip --python <venv>/bin/python`), then `pip install -e .` from the worktree.
- Every command ran with a throwaway `HOME` (`/tmp/engrim-audit-*/home`) and with `XDG_CONFIG_HOME`, `CODEX_HOME`, `COPILOT_HOME`, `ENGRIM_DB` and `ENGRIM_PROJECT` unset, so all writes went to the temp HOME. Nothing touched the real `~/.engrim` or the real agent config dirs.
- The cwd was a scratch project dir (`/tmp/engrim-audit-*/proj`).
- Agent auto-detection was tested twice: first with an empty HOME, then after creating `~/.gemini ~/.cursor ~/.codex ~/.config/opencode ~/.copilot`.
- Codex has no CLI on this machine. `--codex-mcp` was run without `codex` on `PATH`, then again with a stub `codex` script that logs its arguments.
- `pip install engrim` (the PyPI path in the README) was also run in a second fresh venv.
- The first `engrim setup` downloaded `minishlab/potion-base-8M` from the Hugging Face Hub into the temp HOME.
- Existing test suite: `python -m pytest -q` -> **316 passed** (before and after the README edits; only README.md and this file changed).

## Results

"Fixed" means the README text was wrong and has been corrected in `80379d6`. Each changed command was then re-run exactly as now written.

| # | README command / example | Expected per README | Actual | Result |
|---|---|---|---|---|
| 1 | `pip install engrim` | Installs from PyPI | Installed 1.4.11 from PyPI in a fresh venv; `engrim --version` -> `engrim 1.4.11` | PASS |
| 2 | `pip install -e .` (audit install) | n/a | Installs; `engrim` on PATH | PASS |
| 3 | `engrim setup` (nothing detected) | "detects installed environments ... configures them all" | Prints "No specific environment directories detected", **defaults to Claude Code**, wires 4 hooks + status line + CLAUDE.md, downloads embedding model | PASS (fixed: README now says it falls back to Claude Code and mentions the first-run model download) |
| 4 | `engrim setup` (all six dirs present) | Wires each detected env per the bullet list | Detected all 6; wrote every file the bullets describe (agy hooks.json + SKILL.md + both mcp_config.json, Claude settings.json, Cursor mcp.json, OpenCode plugin + opencode.json + AGENTS.md, Copilot hooks/engrim.json + mcp-config.json + settings.json + copilot-instructions.md, Codex hooks.json + AGENTS.md). Codex MCP not touched | PASS |
| 5 | `engrim doctor` | Report like the "Real output" sample | Healthy, exit 0. Format differed from the sample (see #6) | PASS |
| 6 | Doctor "Real output" sample | Matches real output | **Stale**: missing `(self-healing fallback: active)` suffixes, the Cursor and OpenCode sections, Copilot `Assistant capture` line; labels changed (`AGENTS.md guidance: managed`, `MCP registration: valid`, `Engrim status line: valid`); Codex line order differed | FAIL -> fixed (sample replaced with current format, labelled "Example output") |
| 7 | `engrim doctor --fix` (healthy) | No-op, healthy | Healthy, exit 0 | PASS |
| 8 | `engrim doctor --fix` (stale binary path in Claude Code settings.json) | "repairs stale binary paths" | Prints "✓ Repaired Claude Code hooks" and "All detected issues were automatically repaired", but **settings.json is unchanged**; the next `engrim doctor` still reports 4 broken Claude hooks (exit 1) | **FAIL (code bug, see Issue 1)** |
| 9 | `engrim doctor --fix` (stale path in Antigravity, Cursor, Copilot, Codex configs) | Repairs paths | All four repaired; follow-up doctor healthy | PASS |
| 10 | `engrim doctor --json` | JSON report | Valid JSON with platform/database/semantic/environments/issues/fixes | PASS |
| 11 | `engrim setup --agy` | hooks.json PreInvocation/Stop, SKILL.md, two mcp_config.json | Exactly as described; commands match the README text | PASS |
| 12 | `engrim setup --claude` | SessionStart/SessionEnd/Stop/UserPromptSubmit + status line + CLAUDE.md | As described | PASS |
| 13 | `engrim setup --cursor` | `~/.cursor/mcp.json` running `engrim serve --mcp` | As described (absolute path to the engrim binary) | PASS |
| 14 | Windsurf `mcp_config.json` JSON snippet | Valid config | Parses as JSON; matches the shape setup writes for Cursor. Not tested in Windsurf itself | PASS (static check) |
| 15 | `engrim setup --codex` | 4 hooks in `$CODEX_HOME/hooks.json`, managed AGENTS.md block, `/hooks` trust warning | As described | PASS |
| 16 | `engrim setup --codex-mcp` (no `codex` on PATH) | Uses `codex mcp add` | Exits 1: "Codex MCP setup needs the `codex` command on PATH" | PASS (expected; README now says `codex` must be on PATH) |
| 17 | `engrim setup --codex-mcp` (stub `codex`) | Runs `codex mcp add` | Called `codex mcp add engrim -- <bin> serve --mcp`; exit 0 | PASS |
| 18 | `engrim setup --codex --codex-mcp` | Equivalent to #17 | Same call, exit 0 | PASS |
| 19 | `engrim uninstall --codex` | Removes only Engrim hooks, managed block, MCP entry; keeps the rest | hooks.json -> `{"hooks": {}}`; user text in AGENTS.md preserved; called `codex mcp remove engrim` (stub, so config.toml untouched by design of the test) | PASS |
| 20 | `engrim setup --copilot` | hooks/engrim.json (exec+args), mcp-config.json, settings.json status line, instructions note | As described | PASS |
| 21 | `engrim setup --opencode` | plugins/engrim.js, opencode.json `mcp.engrim`, AGENTS.md | As described | PASS |
| 22 | `engrim setup --all` | All envs, Codex MCP stays opt-in | As described; no `codex mcp add` call | PASS |
| 23 | `engrim setup --all --dry-run` | Preview, no writes | Prints plan only | PASS |
| 24 | `engrim serve --mcp` | JSON-RPC stdio, stdout clean | initialize + tools/list OK, stderr empty, 4 tools listed | PASS |
| 25 | `engrim mcp` | Same server | Same responses | PASS |
| 26 | MCP tool signature table | Matches server schemas | `engrim_recall` missing `include_stale`; `engrim_add` missing `project`, `global`, `origin_agent` | FAIL -> fixed |
| 27 | `tools/call` engrim_add / recall / context / review | Work as described | All return results. `engrim_review` with no log returns `safe_to_clear: null` as documented. Unknown MCP client was attributed `origin_agent: "cursor"` (Issue 3) | PASS |
| 28 | `engrim add -t decision -s "..." [--origin-agent agy]` | Adds record | **exit 2**: `invalid choice: 'agy'` (valid: antigravity, claude-code, cursor, codex, opencode, copilot, cli, user) | FAIL -> fixed (now `--origin-agent antigravity`, plus `-d`/`--tags`) |
| 29 | `engrim recall -q "database" [--tag auth]` | Ranked recall, tag filter | Works; tag filter works | PASS |
| 30 | `engrim recall -q ... --log` | Searches raw turns | Works (after `engrim log` turns were added) | PASS |
| 31 | `engrim context [-b 4000]` | Boot pack, `[▶ RESUME HERE]` first, `(via Agent)` provenance | Matches the section 5 sample format | PASS |
| 32 | `engrim hook --agent agy --event boot` | Antigravity boot JSON | `{"injectSteps":[{"ephemeralMessage": ...}]}` | PASS |
| 33 | `engrim hook --agent opencode --event boot\|prompt\|stop` | Pack / minder / log | boot -> pack text; prompt -> "Possibly-relevant project memory" block; stop -> `{"logged": 0, "ok": true}` | PASS |
| 34 | `engrim review [--strict]` | Safe-to-clear check; `--strict` exits 2 when uncaptured | No log: friendly message, exit 0. With an uncaptured decision turn: warning; `--strict` exits 2 | PASS |
| 35 | `engrim prune --keep-days 30` / `--vacuum` / `--all` | Opt-in purge + VACUUM | All work; bare `engrim prune` refuses with guidance (exit 1) | PASS (README now spells out `--all` scope and `--dry-run`) |
| 36 | `engrim list [-k 20] [--tag auth]` | Recent records | Works | PASS |
| 37 | `engrim project [-p \| --global \| --all] [--json]` | Counts | All variants work | PASS |
| 38 | `engrim projects [--json]` | Same as `project --all` | Same output | PASS |
| 39 | `engrim supersede --id 12 --status superseded` | Marks superseded | `updated 1 row(s): #2 -> superseded` | PASS |
| 40 | `engrim retire [--all] [--dry-run] [--json]` | Marks resume-pointer done | All variants work | PASS |
| 41 | `engrim sync [DIR]` | DIR optional | Bare `engrim sync` exits 1: "sync needs a directory path (or --claude ...)". `sync DIR` works and is idempotent; `sync --claude` works | FAIL -> fixed (`engrim sync DIR \| --claude`) |
| 42 | `engrim merge OTHER.db [--dry-run]` | Idempotent merge | dry-run plan, +1 add, re-run +0 add | PASS |
| 43 | `engrim backup COPY.db [--force] [--json]` | Online backup | Works; refuses to overwrite without `--force` (exit 1) | PASS |
| 44 | `engrim setup --strict` (CLI table) | Wires gate mode | Fresh install: OK. **Existing install: no-op** (Stop hook stays non-strict, still prints "already present") | **FAIL on re-run (code bug, see Issue 2)** |
| 45 | `engrim uninstall --all` (newly documented row) | Removes wiring, keeps package and DB | As described; lists what it left unchanged | PASS |
| 46 | Security claims: `0600` DB, WAL, `*.db` gitignored | as stated | DB file 600, dir 700, `journal_mode=wal`, repo .gitignore has `*.db` | PASS |
| 47 | `ENGRIM_EMBED=off` "for zero extra dependencies" | No extra deps | `model2vec` is a hard install dependency; the env var only skips loading the model | FAIL -> fixed wording |
| 48 | Links: `LICENSE`, `examples/gh-aw/` | Exist | Both exist | PASS |

**Totals:** 48 checks. 41 pass (README wording clarified for #3, #16, #35); 5 README errors fixed (#6, #26, #28, #41, #47); 2 failures need code changes (#8, #44).

## Remaining issues that need code changes (README not changed for these)

1. **FIXED (2026-12-14).** **`engrim doctor --fix` does not repair a stale Claude Code binary path but reports success.** (launch-relevant: the README's headline "Self-Healing Diagnostics" claim)
   - Repro: in `~/.claude/settings.json`, change the engrim path in the hooks to `/nonexistent/old/bin/engrim`, then run `engrim doctor --fix`. Output says "✓ Repaired Claude Code hooks ..." and "All detected issues were automatically repaired". `settings.json` is unchanged, and the next `engrim doctor` exits 1 with the same 4 broken hooks.
   - Cause: `apply_repairs()` (`src/engrim/cli.py` ~2331) calls `_setup_claude`. That function treats any existing hook whose command contains the marker (`engrim hook`, `engrim log`, ...) as "already present" (`cli.py` ~1585), so it never rewrites the stale path. The status line has the same problem. Antigravity, Cursor, Copilot and Codex repair correctly.
   - Suggested fix: in `_setup_claude`, when a matching hook's binary fails `_verify_hook_bin`, replace that command instead of skipping it. Re-run doctor after `apply_repairs()` and only print "repaired" for issues that are actually gone. Add a test mirroring the repro.
   - If the fix is not ready for launch, soften the README rows ("checks ... and repairs stale binary paths") to exclude Claude Code.
2. **FIXED (2026-12-14).** **`engrim setup --strict` is a no-op on an existing Claude Code install.** Same "already present" logic: the non-strict Stop hook is kept, and setup prints "✓ Stop hook already present". A user must `engrim uninstall --claude` first. Fix: compare the full command (or the strict flag), not just the marker.
3. **FIXED (2026-12-14): unknown clients are labelled `mcp`, Windsurf is recognised.** **MCP provenance defaults to `cursor` for unknown clients.** `src/engrim/mcp_server.py:213` uses `... or client_agent or "cursor"`. A client whose name has no match (here `"audit"`; likely Windsurf and any other generic MCP client) gets records labelled "(via Cursor)". The README (section 5) says provenance is "automatically populated". Suggest falling back to a neutral value (for example `user` or a new `mcp`).
4. **Cosmetic: `memr(s)`** in the headers of `engrim recall` and `engrim list` (`== 1 memr(s) · project=...`). It looks like a typo for `memory(s)` / `record(s)` and shows up in every screenshot.
5. **Cosmetic: doctor "Embedded Records" can exceed 100%** (`6 / 5` here, `1032 / 956` in the README sample). The numerator counts embeddings for all records, including superseded/done ones; the denominator is active records. Either count only active embeddings or label it `embedded / active`.
6. **Minor: `engrim sync DIR` labels records `(via Claude Code)`** even when DIR is an arbitrary markdown folder, not a Claude memory dir.
7. **Minor: `engrim uninstall --all --dry-run`** says "Would remove Antigravity skill directory" even when it was already removed.

## Not verified (claims, not commands)

These are marketing or performance claims. They cannot be checked by running README commands, so they were left as-is:

- "~30ms" recall / model load times, "~4,000 chars (<1,000 tokens)" pack size (the pack is capped by `-b`; the default 4000 is confirmed).
- Section 4 case study numbers (105 sessions, 153,000 tokens, 186 unit tests: these refer to the trading codebase, not engrim's own 316-test suite).
- Behaviour inside the real host apps (Claude Code, Antigravity, Cursor, Windsurf, Codex, Copilot CLI, OpenCode). Only the config files engrim writes and the hook/MCP stdio contracts were exercised.
