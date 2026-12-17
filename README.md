# gcp-claude-kit

One Claude Code setup for every project. Tools are written once and generic; each workspace describes itself in a small `.claude/kit.json`, and each sub-project (a paper, a service) in its own `<folder>/kit.json`.

| Plugin | Turn on | Contents |
|---|---|---|
| `gcp` | everywhere (user scope) | Hooks: session STATE, rules card per prompt, rules re-injected after compaction, guards that ask before lasting effects, lint after each `.py` edit. Agents: `search`, `web-lookup`, `code-cleaner`, `regression-guard`, `repo-janitor`, `tracker-cleanup`. Skills: `/gcp:review`, `/gcp:log`, `/gcp:status`, `/gcp:handoff` (state note re-injected after compaction and /clear), `/gcp:retro` (proposes setup fixes for your OK), `/gcp:new-project` (adds a sub-project) |
| `gcp-research` | research repos | Agents: `theory-reviewer`, `gpu-perf-auditor`, `lessons-curator`. Skills: `/gcp-research:preflight`, `/gcp-research:new-experiment`. `scripts/gate.py` (commit review gate), experiment README/FINDINGS templates |
| `gcp-prod` | product / team repos | Agent: `pr-merger`. Skill: `/gcp-prod:commit`. Templates: CI workflow, git pre-commit hook |

`global/` holds what plugins cannot carry: `CLAUDE.md` (standing rules → `~/.claude/CLAUDE.md`), `output-styles/answer-first.md` (how replies are written), `statusline.py`, and `settings.reference.json`. `templates/` holds the starting `kit.json` per profile, a rules card, the workspace tracker and the four sub-project files. A workspace's real `kit.json` lives and is versioned in that workspace, never here.

## Install into a workspace

Clone this repo to a permanent place on the machine, then run the installer once per workspace with its profile:

| Profile | Plugins | Starting kit.json |
|---|---|---|
| `research` | `gcp` (user scope) + `gcp-research` (project scope) | `templates/kit.research.json` |
| `prod` | `gcp` (user scope) + `gcp-prod` (project scope) | `templates/kit.prod.json` |

```bash
git clone https://github.com/<you>/gcp-claude-kit.git
python3 gcp-claude-kit/install.py research --project <workspace root>            # plan only
python3 gcp-claude-kit/install.py research --project <workspace root> --apply    # do it
python3 gcp-claude-kit/install.py add-project <folder> --project <root> --apply  # add a sub-project
python3 gcp-claude-kit/install.py --undo --project <workspace root>              # put the last run back
```

Flags: `--statusline` installs the kit status line; `--no-global` skips the standing-rules CLAUDE.md (for a shared account whose sessions other people also run); `--no-output-style` skips the answer-first output style, which is otherwise set on every machine, also with `--no-global`. The `--with-...` flags are under [Third-party extras](#third-party-extras).

The installer moves to `.claude/_retired/<time>/` (nothing is deleted): hand-made agents and skills whose names clash with the kit's, the `hooks` block of the project `settings.json` (backed up) and the `.claude/` scripts those hooks run. It writes `kit.json` from the profile template only if there is none (an existing one only gets `kit_repo` set), adds the rules card if missing, installs `global/CLAUDE.md` (old one retired) and the plugins from this folder. The account's config folder is found automatically (CLAUDE_CONFIG_DIR, else the workspace's `.claude` if it holds the login, else `~/.claude`).

## Third-party extras

Opt-in, one flag each. None is copied into this repo: the installer calls the tool's own installer, against the account's config folder. Every step shows in the dry run.

| Extra | Flag | Where | Version tested (2026-12-17) | `--undo` |
|---|---|---|---|---|
| [rtk](https://github.com/rtk-ai/rtk) (Rust Token Killer: shortens command output) | `--with-rtk` | every machine | 1.4.0 | removes the hook; the program stays |
| [visual-explainer](https://github.com/nicobailon/visual-explainer) (HTML explanation pages) | `--with-visual-explainer` | laptop only, it needs a browser | 0.16.0 | stays; prints the uninstall command |
| [archify](https://github.com/tt-a1i/archify) (diagrams) | `--with-archify` | on demand, for pipeline and data-flow figures; needs Node 22.20+ | 3.3.5 | removes the skill |

The version installed on a machine is printed and kept in that run's `.claude/_retired/<time>/manifest.json`.

- **rtk**: install the program first; without it the installer prints the official command and skips the step. Never `cargo install rtk`: on crates.io that name is another project (Rust Type Kit). Only the hook is added, nothing in `CLAUDE.md`. `rtk bypass <command>` gives full raw output when it is needed (for example full tracebacks). The guards see through `rtk` and `rtk bypass`. The default build contains a source-available part (Business Source License 1.1); `RTK_EDITION=oss` in front of `sh` in the install command gives the Apache-2.0 build.
- **visual-explainer**: writes its pages to `~/.agents/diagrams/`, outside project repos; the installer warns if your home folder is itself a git repo.
- **archify**: writes to `.archify/` in the folder you work in. Add that to the project's `.gitignore`, or name another output folder.
- **graphify**: not installed. Run it on demand, only on large codebases we did not write. Never run `graphify claude install` (it adds an always-on hook). It sends non-code files to the API, so never run it on unpublished drafts.
- **caveman**: skipped; it shortens replies by dropping grammar, and answer-first already keeps them short and readable.
- **UI UX Pro Max**: skipped; it is for designing user interfaces, which these projects do not do.

Third-party plugins and hooks run with your permissions. Review their hooks before installing on the shared lab server, and again after an update.

## Permission prompts

The guards cover the Bash and PowerShell tools. They ask only about commands that would really run: a risky word in a search, an `echo` or a commit message does not prompt. Each question says what Claude wants to do, what could be lost, and which part of the command does it. `permissions.allow` in `global/settings.reference.json` lists read-only commands worth allowing on every machine.

## Several projects in one workspace

A top-level folder holding a `kit.json` is a sub-project, e.g. `geetesh/cvpr_2027/` and `geetesh/neurips_2027/` under one `geetesh/.claude/kit.json`:

- Its keys override the root's for work inside that folder (dicts merge key by key; lists and values replace). Paths stay relative to the workspace root.
- Guard lists (`frozen`, `protected`, `ask`, `layout`, branch lists) add up across the root and every sub-project, so a frozen folder stays frozen wherever a command starts. A sub-project's `guard` block contributes only these lists; `guard.enabled` and `guard.defaults` are set once, in the root config. The `gate` block overlays one level deep (a sub-project's `forbid_patterns` replaces the root's).
- Session start lists each sub-project with its open tracker items and its own `state` commands. The prompt hook adds a sub-project's `rules_card` to the root's when the session works inside it. After compaction the root's rules and every active sub-project's `CLAUDE.md` are restated; `"active": false` leaves an archived one out.
- `add-project <folder>` (or `/gcp:new-project`) creates `CLAUDE.md` (rules; Claude Code loads it when working in the folder), `PROJECT.md` (goal, claims, state), `TRACKER.md` and `kit.json`, never overwriting, and lists the folder in the workspace `TRACKER.md`.

## Updating

Claude Code reads the plugins straight from this folder. Change something, `git commit` and `git push`; on every other machine `git pull`, then start a new session (or `/reload-plugins`). Hooks need Python 3.8+ and bash (Git Bash on Windows).

## kit.json

Paths are relative to the workspace root (the folder holding `.claude/`), in sub-project files too. Every key is optional; a missing file means defaults. Keys starting with `_` are notes.

| Key | Used by | Meaning |
|---|---|---|
| `python.interpreter` / `ruff` / `formatter` (`ruff`\|`black`) / `line_length` / `comment_width` / `comment_max_lines` | code-cleaner, regression-guard, post-edit lint | `interpreter: "nearest-venv"` picks the closest `venv/` |
| `tracker.path` / `format` (`terse`\|`timesheet`) / `hours` / `readme_state` | /log, tracker-cleanup, /status | |
| `rules_card` | prompt hook | file injected on every prompt |
| `state_file` | session/compact hook, /handoff | handoff note, default `.claude/STATE.md` |
| `kit_repo` | /retro, /new-project | path of this repo, set by the installer |
| `active` | compact hook, /status | sub-project only: false keeps its CLAUDE.md out of what is restated after compaction |
| `prompt_commands` | prompt hook | commands whose output is added on every prompt |
| `state` (list of `{label, cmd}`) | session/compact hook, /status | default: git summary |
| `compact_reinject` (list of `{file, from, to}`) | compact hook | default: nearest CLAUDE.md in full; `from`/`to` cut a section by heading |
| `guard.enabled` / `defaults` | guards | `defaults`: ask on force-push, `reset --hard`, `clean -f`, `stash drop`, `pkill`/`killall` (PowerShell: `Stop-Process` by name, `taskkill /IM`), `tmux kill-*` |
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

Test a hook without Claude: `echo '{"tool_input":{"command":"rm -rf results/x"},"cwd":"'$PWD'"}' | CLAUDE_PROJECT_DIR=$PWD python3 plugins/gcp/scripts/guard.py pre-bash`. `python3 tests/test_hooks.py` runs the full set.
