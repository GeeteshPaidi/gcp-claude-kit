---
name: new-project
description: Add a sub-project (a paper, a service, any project with its own goal) to a multi-project workspace - scaffolds <folder>/CLAUDE.md, PROJECT.md, TRACKER.md and kit.json from the kit templates, lists it in the workspace TRACKER.md, then fills the goal with the user. Use when the user starts a new paper or project folder in this workspace.
argument-hint: <folder-name> [goal]
allowed-tools: Bash, Read, Edit, AskUserQuestion
---

Sub-project: $ARGUMENTS (ask for a top-level folder name if missing, e.g. `neurips_2027`)

1. Kit repo: `kit_repo` in `.claude/kit.json`. If it is missing, ask where the gcp-claude-kit clone is.
2. Plan: `python3 <kit_repo>/install.py add-project <folder> --project "$CLAUDE_PROJECT_DIR"`. It never overwrites; existing files show as `keep`. Show the plan in one short list and ask once with AskUserQuestion (Create / Change something).
3. On OK, run the same command with `--apply`.
4. Fill in with the user, asking rather than guessing: the PROJECT.md goal line and first claims, the workspace TRACKER.md row ("What" column), and the kit.json guard lists (`frozen`: folders nobody edits, e.g. data splits; `protected`: folder names `rm -r` must ask about, e.g. results). Leave a placeholder where the user has no answer yet.
5. Report the files created and what is still a placeholder. Undo: `python3 <kit_repo>/install.py --undo --project <root>`.
