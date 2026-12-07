---
name: handoff
description: Write or update the handoff note (.claude/STATE.md) so work survives compaction, /clear or a new session without redoing anything. Use at the end of a stage, before /clear, before a long run, or when the user says "handoff" or "save state".
allowed-tools: Read, Write, Edit, Bash
model: haiku
---

Path: `state_file` in the workspace `.claude/kit.json` (default `.claude/STATE.md`); one note per workspace, so name the sub-project(s) the task is in. The gcp hooks re-inject it at session start, after `/clear` and after every compaction, so keep it under ~60 lines. Rewrite it in place; it holds the present state, not a history (history goes to the tracker via `/gcp:log`).

```markdown
# STATE — <task> (updated <YYYY-MM-DD HH:MM IST>)

## Request
What the user asked for, in their words, plus any constraints they set.

## Done when
The completion criteria, checkable.

## Verified facts (do not redo)
- tests pass at commit <sha> (`<command>`)
- theory-reviewer: <metric> CORRECT
- read <file>:<lines> — <what it showed>

## Progress
- [x] finished steps
- [ ] next step  ← NEXT: <exact next action>

## Files and references
Paths, run folders, tmux windows, commands that matter.

## Open questions
What is waiting on the user.
```

Rules: only facts you checked in this session go under "Verified facts", each with how it was checked (commit, command, file:lines). Never copy numbers you did not see. Delete lines that are no longer true.
