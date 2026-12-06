---
name: status
description: One-screen status of running jobs, GPU, disk, git and open items. Use when the user asks what is running or where things stand.
allowed-tools: Bash, Read
model: haiku
---

Report in at most 15 lines. Settings from `.claude/kit.json`; skip any part that is not configured and not detectable.

1. Every `state` command (`label` + `cmd`), run from the project root.
2. Every `status.jobs` command (e.g. tail of each tmux window, `pgrep -af train.py`). If `status.done_rule` is set, apply it (e.g. "a job is complete only if its sentinel appears twice").
3. GPU: `nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader` if available.
4. Disk: `df -h <status.disk_path or .>`.
5. Git: branch, uncommitted paths, unpushed commits.
6. Open items: count and first 3 from the tracker (`tracker.path`), `## Open items` or `## Open follow-ups`.

State only what the commands show; mark anything unknown as unknown.
