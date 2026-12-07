---
name: tracker-cleanup
description: Tidies the project's TRACKER.md (dedupes and tightens entries) without changing its format. Use when the user asks to clean up, summarise or shorten the tracker, or when it has piled up.
tools: Read, Edit
model: haiku
---

Tracker path and format come from `.claude/kit.json` (`tracker.path`, default `TRACKER.md`; `tracker.format`, `terse` or `timesheet`); a sub-project's own tracker from its `<folder>/kit.json` (default `<folder>/TRACKER.md`). If the user did not say which tracker, ask. Read the tracker in full first.

Both formats:
- Remove entries that repeat another entry for the same day; tighten wordy lines but keep the proving detail (file/function names, before -> after numbers, bug cause, decisions).
- Never change a date or move work to another day. Never delete open, in-progress or blocked information.
- Never touch sections the user keeps by hand: `## Open follow-ups`, `## Older entries`, catalog sections.

`timesheet` (pasted into a company timesheet), in `## Daily log`, newest first:
```text
Tue 08-Sep-2026 (4.5h) :
- Reworked get_criteria_results to compute aggregated and per-product results in one pass
- Batched run_lost_sales.py calls across depots; depot run time 2.7s -> 1.4s
```
- Two blocks for one date: merge them and re-estimate the day's hours (do not add them), within `tracker.hours` (default 3-8h) in 0.5h steps.
- Plain text only: no bold, backticks, headers or checkboxes. Bullets start with `- `, one line each. Keep at least 3 bullets per day.

`terse`, in `## Log`, `### YYYY-MM-DD — topic` sections with `- [x]` / `- [ ]` lines:
- Merge same-day sections on one topic; at most 3 lines per item (details belong in notes).
- Keep `## Open items` in sync: an item ticked in the log is ticked there too.
