---
name: commit
description: Commit the current work the project's way - format, stage files explicitly, show a commit summary and get the user's OK, then commit (and push only if asked). Use whenever the user asks to commit or push.
argument-hint: [message hint]
allowed-tools: Bash, Read, Agent, AskUserQuestion
---

Hint: $ARGUMENTS

Settings from `.claude/kit.json` (overridden by `<folder>/kit.json` when working inside a sub-project folder) key `commit`: `style` — `add-updt` (`add:` for new files, `updt:` for changes; the body lists the files, the author and the message), `scoped` (`<area>: what changed and why`), or `conventional` (`feat:`, `fix:` …); `author` (name to state when the style needs it); `push` (default false: push only when asked).

1. `git status --short` and `git diff --stat`. Refuse to stage data, weights, outputs, caches, `.env` or files > 5 MB; list them instead.
2. Run `code-cleaner` on the changed `.py` files if it has not run since the last edit.
3. Group the changes into one or more commits by topic. For each: the files (staged by name, never `git add -A`), and the message in the project's style.
4. Show the summary (commits, files, messages) and ask once with AskUserQuestion (Commit / Commit and push / Change something).
5. Commit. Never add Claude as co-author or a "generated with" line. Push only if chosen; never force-push, never push to a protected branch.
