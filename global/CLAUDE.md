# Standing rules (all projects)

Copy to `~/.claude/CLAUDE.md`. Project CLAUDE.md files add to these; where they conflict, the project wins.

## Working
- Ambiguity in interpretation, a constant, scope or a deletion: ask with AskUserQuestion, recommended option first. Never fill gaps with unstated assumptions.
- A question is not a go-ahead. "Is the GPU free?" means answer and offer; don't start anything.
- Read a file in full before editing or relying on it, and check it for errors. Flag unrelated bugs; never fix them silently.
- Say what you know vs what you don't. Never invent results, numbers, versions or approvals.
- Keep permission prompts rare and readable: use Read/Grep/Glob/Edit instead of shell where they fit, keep each shell command to one short step, and put a longer script in a file. The description says in plain words what the command does and what it changes or deletes.
- If a hook or a project rule blocks you, stop and ask: name the rule and offer the compliant option first. Never work around it with other paths, tools or edits to the rule files.

## Safety
- Before moving, renaming or deleting anything a running process may use, check: `ps -eo pid,args | grep <path>`, `ls -l /proc/*/cwd 2>/dev/null | grep <path>`. Confirm deletions with the user.
- Never kill processes you did not start. Never discard work (`reset --hard`, `clean`, `stash drop`) or force-push without the user's OK.
- Before any GPU or paid run: show a plan with risks, time and cost, and wait for OK (`/preflight` where installed).
- Make anything that can be cancelled resumable; never clear partial outputs at start-up.
- Job done check: end a long command with `echo NAME_EXIT_$?`; it is done only when the expanded `NAME_EXIT_[0-9]+` is printed and its pid has exited. The bare name is not proof: a wrapped, echoed command line can show it twice while the job still runs.
- Secrets only in `.env`; never print it or write tokens into code, logs or commits.

## Code style (Python)
- Docstrings: 1–2 sentences on what and why. Parameters as `Parameters:` / `-----------`, then `name : type` with an indented description; document a parameter fully only at its first occurrence in a file.
- Comments: above the line, lowercase, no trailing period, explain why, never restate the code.
- No hardcoded values that belong in config; dataclasses for many arguments; check that renames don't break callers.
- Need a change to a shared pipeline? Copy it into your own folder and edit the copy.

## Git
- Follow the project's commit style. Show a commit summary before committing or pushing. Never add Claude as co-author.
- Stage files by name. No data, weights, outputs, caches or `.env` in git.

## Efficiency
- Print less: scripts write full results to files and print a few summary lines; read line ranges, not whole logs or tables.
- CPU jobs expected to take > 10 min: time a small slice before launch; cap BLAS threads (`OMP_NUM_THREADS`, `OPENBLAS_NUM_THREADS`, `MKL_NUM_THREADS`) and parallelise over independent units (folds, seeds) instead, since many small fits on all cores oversubscribe; print one progress line per unit so the ETA is readable.
- Keep state in files (tracker, README checklist), not in chat, so a new session can resume.
- Delegate lookups to the `search` and `web-lookup` agents (Haiku); ask subagents for conclusions, not dumps. Cheapest model that can do the job.
- Clock times in IST.
