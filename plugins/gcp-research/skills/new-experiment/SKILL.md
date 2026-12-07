---
name: new-experiment
description: Start a NEW experiment (or re-create a missing one for an existing branch) - own branch/worktree or folder, README and FINDINGS from the template, past lessons read, a "What could go wrong" table shown to the user, then pause for their OK. Not for continuing work in an existing experiment.
argument-hint: <short-kebab-name> [goal]
allowed-tools: Bash, Read, Write, Edit, Agent, AskUserQuestion
---

Experiment: $ARGUMENTS (ask for a short kebab-case name if missing)

Settings from `.claude/kit.json` (overridden by `<folder>/kit.json` when working inside a sub-project folder) key `experiments`: `mode` (`worktree` = own git worktree + branch, for shared repos; `folder` = a folder in the current checkout), `worktrees_dir` (default `.worktrees`), `branch_prefix` (default `exp/`), `base` (default `origin/main`), `folder` (default `experiments/{name}`), `template` (default the kit's `templates/` next to this skill's plugin), `env_link` (a shared env to symlink as `.venv`; never create a new env), `lessons` (default `docs/LESSONS.md`).

1. Already exists? `git worktree list` / `ls <folder>`. If yes, resume there instead.
2. Create:
   - worktree mode: `git fetch origin && git worktree add <worktrees_dir>/<name> -b <branch_prefix><name> <base>`; `ln -s <env_link> <worktree>/.venv` if set. Never `git switch`/`checkout` in a shared main checkout.
   - folder mode: create `<folder>`.
   Then copy `README.md` and `FINDINGS.md` from the template into the experiment folder and fill the goal.
3. Lessons: read `<lessons>` (and the FINDINGS of the 2–3 closest past experiments it points to). If it is older than the newest FINDINGS.md you know of, run `lessons-curator` "update" first.
4. Fill the README "What could go wrong" table: every past lesson that applies (with its source), the risks of this design (data, confounds, leakage, metric/judge gaming, overfitting, noise vs expected effect size, seeds, cost, failed boots, storage, shared-GPU memory), and the guard for each.
5. **Stop.** Show the table, the plan, time and cost in chat and ask once with AskUserQuestion. Run nothing on a GPU or paid service until the user says OK; then record the OK date in the README.
6. While it runs: keep FINDINGS.md current after every run that produces a number; when it ends or stops, set the verdict and run `lessons-curator` "update".
