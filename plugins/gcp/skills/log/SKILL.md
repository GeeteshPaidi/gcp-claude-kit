---
name: log
description: Append a dated entry for today's work to the right TRACKER.md (a sub-project's, or the workspace's for cross-project work) in its format (terse log or timesheet block), and update the state section if it changed.
argument-hint: <what happened>
allowed-tools: Read, Edit, Bash
model: haiku
---

Entry: $ARGUMENTS

Settings from `.claude/kit.json` (overridden by `<folder>/kit.json` when working inside a sub-project folder): `tracker.path` (default `TRACKER.md`; in a sub-project `<folder>/TRACKER.md`), `tracker.format` (`terse` default, or `timesheet`), `tracker.hours` (timesheet range, default `3-8`), `tracker.readme_state` (optional README / PROJECT.md whose `## State` bullets track what is running).

0. Pick the tracker: the sub-project the entry is about; work that spans projects (shared environments, compute, the kit) goes to the workspace tracker. Ask in one line if unclear.
1. Read the tracker in full.
2. `terse`: under `## Log`, add `### <YYYY-MM-DD> — <topic>` (or extend today's) with `- [x]` / `- [ ]` lines: what happened, file or commit, result. At most 3 lines per item; details belong in notes. Tick or add items in `## Open items` only if this entry finishes or creates one.
3. `timesheet`: under `## Daily log`, newest first, one plain-text block per day: `Ddd DD-Mon-YYYY (Nh) :` then dense `- ` bullets with the proving detail (file/function names, before -> after numbers). No markdown inside blocks. If today's block exists, extend it and re-estimate the hours within the range in 0.5h steps.
4. If `readme_state` is set and the running/stopped state changed, update its `## State` bullets.
5. No dates or attributions inside CLAUDE.md files.
