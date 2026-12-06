# gcp-claude-kit

One Claude Code setup for every project. Tools are written once and generic; each project describes itself in a small `.claude/kit.json`.

| Plugin | Turn on | Contents |
|---|---|---|
| `gcp` | everywhere (user scope) | Hooks: session STATE, rules card per prompt, rules re-injected after compaction, guards that ask before lasting effects, lint after each `.py` edit. Agents: `search`, `web-lookup`, `code-cleaner`, `regression-guard`, `repo-janitor`, `tracker-cleanup`. Skills: `/gcp:review`, `/gcp:log`, `/gcp:status`, `/gcp:handoff` (state note re-injected after compaction and /clear), `/gcp:retro` (proposes setup fixes for your OK) |
| `gcp-research` | research repos | Agents: `theory-reviewer`, `gpu-perf-auditor`, `lessons-curator`. Skills: `/gcp-research:preflight`, `/gcp-research:new-experiment`. `scripts/gate.py` (commit review gate), experiment README/FINDINGS templates |
| `gcp-prod` | product / team repos | Agent: `pr-merger`. Skill: `/gcp-prod:commit`. Templates: CI workflow, git pre-commit hook |

`global/` holds what plugins cannot carry: `CLAUDE.md` (standing rules → `~/.claude/CLAUDE.md`), `statusline.py`, and `settings.reference.json`. `projects/` holds the ready configs for cvpr_2027, PL and sarvam; `install.py` puts them in place.

## Install into a workspace

Clone this repo to a permanent place on the machine, then run the installer once per workspace:

```bash
git clone https://github.com/<you>/gcp-claude-kit.git
python3 gcp-claude-kit/install.py <cvpr_2027|PL|sarvam> --project <workspace root>           # plan only
python3 gcp-claude-kit/install.py <cvpr_2027|PL|sarvam> --project <workspace root> --apply   # do it
python3 gcp-claude-kit/install.py --undo --project <workspace root>                         # put it back
```

The installer moves the old agents, skills and hooks to `.claude/_retired/<time>/` (nothing is deleted), copies in `kit.json` (with `kit_repo` set to this folder) and the rules card, installs `global/CLAUDE.md` (old one retired), removes old hook blocks from `settings.json` (backed up) and installs the plugins from this folder. The account's config folder is found automatically (CLAUDE_CONFIG_DIR, else the workspace's `.claude` if it holds the login, else `~/.claude`). Sarvam keeps its own guard and gets no global CLAUDE.md.

## Updating

Claude Code reads the plugins straight from this folder. Change something, `git commit` and `git push`; on every other machine `git pull`, then start a new session (or `/reload-plugins`). New project: write its `.claude/kit.json` and `claude plugin install gcp-research@gcp-claude-kit --scope project` (or `gcp-prod`). Hooks need Python 3.8+ and bash (Git Bash on Windows).

## kit.json

Paths are relative to the project root (the folder holding `.claude/`). Every key is optional; a missing file means defaults. Keys starting with `_` are notes.

| Key | Used by | Meaning |
|---|---|---|
| `python.interpreter` / `ruff` / `formatter` (`ruff`\|`black`) / `line_length` / `comment_width` / `comment_max_lines` | code-cleaner, regression-guard, post-edit lint | `interpreter: "nearest-venv"` picks the closest `venv/` |
| `tracker.path` / `format` (`terse`\|`timesheet`) / `hours` / `readme_state` | /log, tracker-cleanup, /status | |
| `rules_card` | prompt hook | file injected on every prompt |
| `state_file` | session/compact hook, /handoff | handoff note, default `.claude/STATE.md` |
| `kit_repo` | /retro | path of this repo, where approved fixes go |
| `prompt_commands` | prompt hook | commands whose output is added on every prompt |
| `state` (list of `{label, cmd}`) | session/compact hook, /status | default: git summary |
| `compact_reinject` (list of `{file, from, to}`) | compact hook | default: nearest CLAUDE.md in full; `from`/`to` cut a section by heading |
| `guard.enabled` / `defaults` | guards | `defaults`: ask on force-push, `reset --hard`, `clean -f`, `stash drop`, `pkill`/`killall`, `tmux kill-*` |
| `guard.frozen` | pre-write | ask before any edit inside (globs allowed) |
| `guard.protected` | pre-bash | ask before `rm -r` reaches these folder names |
| `guard.protected_branches` / `write_blocked_branches` | pre-bash / pre-write | ask on commit/merge/push to them / on edits in a checkout on them |
| `guard.ask` (list of `{pattern, reason, exempt_agents}`) | pre-bash | extra regex rules; `exempt_agents` lets e.g. `pr-merger` through |
| `guard.layout` (list of `{dir, allowed}`) | pre-write, pre-bash, post-bash | ask before new entries in `dir`; report strays after commands |
| `review.workdir` / `importer_dirs` / `test_cmd` / `sources_of_truth` / `variance_unit` / `never_touch` | regression-guard, theory-reviewer, repo-janitor | |
| `gpu.*` (`disk_path`, `min_free_gb`, `memory_table`, `hold_file`, `hold_default`, `reserve_gib`, `precision`, `session`, `notes`) | /preflight, gpu-perf-auditor | |
| `gate.*` (`base`, `max_mb`, `forbid_patterns`, `own_folder`, `own_folder_branches`, `shared_ok`, `required_files`, `must_have`, `allow_big`) | gate.py | |
| `status.jobs` / `done_rule` / `disk_path` | /status | |
| `statusline` (list of commands) | statusline.py | extra fields |
| `experiments.*` (`mode`, `worktrees_dir`, `branch_prefix`, `base`, `folder`, `template`, `env_link`, `lessons`, `lessons_branch`) | /new-experiment, lessons-curator | |
| `commit.style` (`add-updt`\|`scoped`\|`conventional`) / `author` / `push` | /commit | |
| `prod.*` (`main`, `structure`, `gh_user`, `test_cmd`, `max_mb`, `storage`) | pr-merger | |

## Design rules

- Guards ask; they never silently block, and they fail open (a bug in a hook never stops work).
- No gate sits in front of a launch as a hook: prompts stall unattended runs. `gate.py` is a CLI that `/preflight` calls.
- Reviewer agents report and never fix; only gatekeepers (`pr-merger`) make mechanical fixes.
- Cheapest model per job: Haiku for search, formatting and logging; Sonnet for review; Opus for theory and merging.
- No docformatter: it breaks the `Parameters:` / `-----------` docstrings.

Test a hook without Claude: `echo '{"tool_input":{"command":"rm -rf results/x"},"cwd":"'$PWD'"}' | CLAUDE_PROJECT_DIR=$PWD python3 plugins/gcp/scripts/guard.py pre-bash`. `tests/run_tests.sh` runs the full set.
