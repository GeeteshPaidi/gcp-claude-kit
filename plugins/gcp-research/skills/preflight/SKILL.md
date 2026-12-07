---
name: preflight
description: Mandatory checks before launching any GPU or paid job (training, inference, scoring, eval submit, remote/Vast run) - committed and reviewed code, disk, GPU headroom, performance audit, smoke test, then a launch plan the user approves. Use before every such launch.
argument-hint: <launch command or campaign script>
allowed-tools: Bash, Read, Agent, AskUserQuestion
---

Target: $ARGUMENTS

Settings from `.claude/kit.json` (overridden by `<folder>/kit.json` when working inside a sub-project folder): `gpu` (`disk_path`, `min_free_gb` default 50, `memory_table`, `hold_file` + `hold_default`, `reserve_gib`, `session`, `notes`), `gate` (review gate), the workspace and sub-project CLAUDE.md for launch conventions. Gate script: `${CLAUDE_PLUGIN_ROOT}/scripts/gate.py` (if the variable is unset, find `gate.py` under `~/.claude/plugins`).

1. Code: `python <gate.py> check <folder whose code runs>`. Any FAIL: stop, fix with the user (or run `code-cleaner` / the project's reviewer agent), commit, re-check. Record `git rev-parse --short HEAD` for the run notes.
2. Disk: `df -h <disk_path>`; estimate the job's output size (weights, predictions, logits, logs); stop if it would leave less than `min_free_gb`.
3. GPU: `nvidia-smi`; peak from `memory_table` (measure with a short smoke run if missing); lanes ≤ (free − reserve) / (peak + 1). If a hold must lend memory, plan `echo <n> > <hold_file>`, wait 30 s, and restore `hold_default` when the job ends (put the restore in the watcher). Never kill processes you did not start.
4. Spawn `gpu-perf-auditor` on the target and include its table.
5. Smoke test (1–2 epochs or a few batches) unless this exact config and commit already ran.
6. Present one launch plan card: command, where it runs (tmux window / remote), lanes, ETA from the smoke run, cost if paid, watcher that chains scoring and restores the hold, risks. Ask once with AskUserQuestion (Launch / Change something). Approval-only levers stay off unless approved.
7. On Launch: `python <gate.py> approve <folder> --summary "<what was checked>"` (add `--must-have` if kit.json `gate.must_have` is set), then launch. The run must use exactly the approved commit.

A question about the GPU ("is it free?") is not a go-ahead: answer and offer, do not launch.
