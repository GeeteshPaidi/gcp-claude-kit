---
name: retro
description: After a task, find where the setup (CLAUDE.md, kit.json, skills, agents, hooks) let you down and propose small fixes for the user to approve. Use when the user says "retro", "what went wrong", or after a session with corrections or redone work.
allowed-tools: Read, Grep, Glob, Bash, Edit, AskUserQuestion
---

Improve the harness, never silently: nothing changes without the user's OK.

1. Collect evidence from this session: user corrections, hook prompts that fired, work that was redone (same file read or command run twice), wrong assumptions, things the user had to repeat. One line each, with what happened.
2. For each, name the cause in the setup: a missing or vague rule, a skill step, a kit.json value, a guard that fired wrongly or not at all. Skip one-offs that a rule would not have prevented.
3. Propose at most 5 fixes, each as a small diff to one file, saying which file is in the kit repo (`kit_repo` in `.claude/kit.json`) and which is project-local. Prefer making a rule clearer over adding a new one; prefer kit.json over code.
4. If the kit repo has tests (`tests/test_hooks.py`), run them after applying a hook change.
5. Show the fixes and ask once with AskUserQuestion (multi-select: which to apply). Apply only the chosen ones, then add one dated line per change to `CHANGELOG.md` in the kit repo.

Never weaken a guard, a "never" rule or a review step to make work faster, and never edit guard files to get past a rule. Those changes need the user to ask for them explicitly.
