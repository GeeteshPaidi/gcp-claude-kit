# Changelog

## 2026-12-17 (gcp 1.2.1)

Added
- The guard also covers the PowerShell tool: the same rules, plus `Remove-Item -Recurse` in protected folders, `Stop-Process` by name and `taskkill /IM`. Stopping one process by its id does not ask.

## 2026-12-17

Added
- Output style `answer-first`, set by every install (`--no-output-style` skips it); `--undo` restores the previous style.
- Opt-in extras: `--with-rtk`, `--with-visual-explainer`, `--with-archify` (`extras.py`). Tested with rtk 1.4.0, visual-explainer 0.16.0, archify 3.3.5.
- Rules card: lines on `rtk bypass` and on short, described shell commands. `--with-rtk` adds the rtk line to an existing card.
- `.claude/settings.json` and `settings.reference.json`: read-only commands that need no prompt.

Changed (gcp 1.2.0)
- Guard questions say in plain words what would happen, the risk, and the part of the command that does it.
- The built-in rules skip text that is never run (searches, `echo`, commit messages) and flags of a later command.
- The guard sees through `rtk` and `rtk bypass`.
- A re-install keeps the rtk hook when the workspace's `.claude` is also the account config (lab server).

Fixed
- Guard: `git -C <dir> push --force` now asks; a `#` comment no longer hides an `rm -r` on a later line.
- Windows: the tests use Git Bash instead of the WSL one; the status line shows the branch.
