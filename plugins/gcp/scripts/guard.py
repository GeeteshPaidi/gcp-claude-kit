"""Guards for actions with lasting effects. Rule hits ask the person; they never block silently.

Usage: ``guard.py pre-write | pre-bash | post-py | post-bash`` with the hook JSON on stdin. Rules come from the
``guard`` blocks of ``<root>/.claude/kit.json`` and every sub-project ``kit.json`` (lists add up); with no file
only the built-in rules run. Every mode fails open: a bug in the guard never stops work.
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

from kitlib import ask, emit, get, git, load_config, project_dir, read_event, rel_parts, resolve_tool, under

# built-in rules: (pattern, reason); kit.json "guard.defaults": false turns them off
DEFAULT_RULES = [
    (r"\bgit\s+push\b.*\s(-f|--force|--force-with-lease)\b", "force-push rewrites remote history"),
    (r"\bgit\s+reset\s+.*--hard\b|\bgit\s+reset\s+--hard\b", "git reset --hard discards uncommitted work"),
    (r"\bgit\s+clean\s+-\w*f", "git clean -f deletes untracked files"),
    (r"\bgit\s+stash\s+(drop|clear)\b", "dropping a stash loses its changes"),
    (r"\b(pkill|killall)\b", "a pattern kill can end someone else's or a long-running process"),
    (r"\btmux\s+kill-(window|session|pane|server)\b", "killing a tmux target can end a long run"),
]
SEPARATORS = {"&&", "||", ";", "|", "&", "(", ")"}


def segments(command: str, cwd: Path) -> list[tuple[Path, list[str]]]:
    """Simple commands in ``command`` with the folder each runs in (tracks ``cd``; heredoc bodies dropped).

    Parameters:
    -----------
    command : str
        full shell command from the Bash tool
    cwd : Path
        folder the command starts in
    """
    command = re.sub(r"<<-?\s*['\"]?(\w+)['\"]?[^\n]*\n.*?\n\s*\1\s*(\n|$)", "\n", command, flags=re.S)
    command = command.replace("\\\n", " ").replace("\n", " ; ")
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        tokens = command.split()
    out, current, folder = [], [], cwd
    for token in tokens + [";"]:
        if token in SEPARATORS or (token and set(token) <= set(";&|()")):
            while current and re.match(r"^[A-Za-z_]\w*=", current[0]):
                current.pop(0)  # env prefixes are not the program; drop them so argv[0] is the command
            if current:
                argv = [os.path.expanduser(t) for t in current]
                out.append((folder, argv))
                if argv[0] == "cd" and len(argv) > 1:
                    folder = (folder / argv[1]).resolve()
            current = []
        else:
            current.append(token)
    return out


def check_rm(argv: list[str], folder: Path, project: Path, protected: list[str]) -> None:
    """Ask before a recursive ``rm`` reaches a protected folder, naming every target."""
    if os.path.basename(argv[0]) != "rm":
        return
    flags = [a for a in argv[1:] if a.startswith("-")]
    if not any(re.match(r"^-\w*[rR]", f) or f == "--recursive" for f in flags):
        return
    targets = [a for a in argv[1:] if not a.startswith("-")]
    hits = []
    for target in targets:
        parts = rel_parts(folder / target, project)
        if parts is not None and any(under(parts[i:], protected) for i in range(len(parts))):
            hits.append(target)
    if hits:
        ask(f"recursive delete of {', '.join(hits)} (protected folder in kit.json guard.protected)")


def check_git(argv: list[str], folder: Path, branches: list[str]) -> None:
    """Ask before ``git commit/merge/push`` lands on a protected branch."""
    if os.path.basename(argv[0]) != "git" or not branches:
        return
    rest, where = argv[1:], folder
    while rest and rest[0].startswith("-"):
        if rest[0] == "-C" and len(rest) > 1:
            where, rest = (folder / rest[1]).resolve(), rest[2:]
        elif rest[0] == "-c" and len(rest) > 1:
            rest = rest[2:]
        else:
            rest = rest[1:]
    if not rest or rest[0] not in ("commit", "merge", "push"):
        return
    current = git(where, "rev-parse", "--abbrev-ref", "HEAD")
    refs = [a for a in rest[1:] if not a.startswith("-")]
    to_protected = any(r.split(":")[-1] in branches for r in refs[1:])
    if (rest[0] in ("commit", "merge") and current in branches) or (
        rest[0] == "push" and (to_protected or (len(refs) <= 1 and current in branches))
    ):
        ask(f"git {rest[0]} on protected branch ({current or 'target'}); work on a branch and open a PR instead")


def layout_problem(path: Path, project: Path, layout: list[dict]) -> str | None:
    """Reason if creating ``path`` adds an entry a ``guard.layout`` rule does not allow, else None."""
    if path.exists():
        return None
    for rule in layout:
        root = (project / rule.get("dir", ".")).resolve()
        try:
            first = Path(os.path.abspath(path)).relative_to(root).parts[0]
        except (ValueError, IndexError):
            continue
        allowed = rule.get("allowed", [])
        if first not in allowed:
            return f"'{first}' would be a new entry in {rule.get('dir', '.')}/ (allowed: {', '.join(allowed)})"
    return None


def pre_write(event: dict, project: Path, guard: dict) -> None:
    """Ask before writing inside a frozen folder, outside the allowed layout, or in a checkout on a protected branch."""
    tool_input = event.get("tool_input") or {}
    target = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not target:
        return
    path = Path(target)
    parts = rel_parts(path, project)
    if parts is not None and (hit := under(parts, guard.get("frozen", []))):
        ask(f"edit inside {hit}/, which is frozen (kit.json guard.frozen)")
    if why := layout_problem(path, project, guard.get("layout", [])):
        ask(why)
    blocked = guard.get("write_blocked_branches", [])
    if blocked:
        folder = path.parent
        while not folder.exists() and folder != folder.parent:
            folder = folder.parent
        branch = git(folder, "rev-parse", "--abbrev-ref", "HEAD")
        if branch in blocked:
            ask(f"this checkout is on '{branch}'; make changes on a branch (worktree) instead")


def pre_bash(event: dict, project: Path, guard: dict) -> None:
    """Ask before shell commands with lasting effects, naming what they touch."""
    command = (event.get("tool_input") or {}).get("command", "")
    agent = event.get("agent_type") or ""
    cwd = Path(event.get("cwd") or project)
    rules = (DEFAULT_RULES if guard.get("defaults", True) else []) + [
        (r["pattern"], r.get("reason", "rule in kit.json guard.ask"))
        for r in guard.get("ask", [])
        if agent not in r.get("exempt_agents", [])
    ]
    for pattern, reason in rules:
        if re.search(pattern, command, flags=re.MULTILINE):
            ask(reason)
    for folder, argv in segments(command, cwd):
        check_rm(argv, folder, project, guard.get("protected", []))
        check_git(argv, folder, guard.get("protected_branches", []))
        if os.path.basename(argv[0]) == "mkdir":
            for target in (a for a in argv[1:] if not a.startswith("-")):
                if why := layout_problem(folder / target, project, guard.get("layout", [])):
                    ask(why)


def post_bash(event: dict, project: Path, guard: dict) -> None:
    """After a shell command, report entries that break the configured layout so they get moved."""
    stray = []
    for rule in guard.get("layout", []):
        root = project / rule.get("dir", ".")
        if root.is_dir():
            stray += [str(root / n) for n in sorted(os.listdir(root)) if n not in rule.get("allowed", [])]
    if stray:
        emit("PostToolUse", "Layout rule broken: " + ", ".join(stray) + ". Move or delete them before continuing.")


def post_py(event: dict, project: Path, config: dict) -> None:
    """Report syntax errors and undefined names right after a Python file is edited."""
    target = (event.get("tool_input") or {}).get("file_path", "")
    if not target.endswith(".py") or not Path(target).exists():
        return
    ruff = resolve_tool(project, get(config, "python.ruff"), "ruff")
    if ruff:
        # E9/F63/F7/F82: syntax errors, broken comparisons, misplaced statements, undefined names
        command = [ruff, "check", "--quiet", "--no-cache", "--select", "E9,F63,F7,F82", target]
    else:
        command = [sys.executable, "-m", "py_compile", target]
    result = subprocess.run(command, capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        print(f"errors after the edit:\n{(result.stdout + result.stderr).strip()}", file=sys.stderr)
        sys.exit(2)


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    event = read_event()
    project = project_dir(event)
    # the edited file picks its sub-project's settings (e.g. its ruff); guard lists are the union of all
    config, _ = load_config(project, (event.get("tool_input") or {}).get("file_path"))
    guard = get(config, "guard", {}) or {}
    if mode == "post-py":
        post_py(event, project, config)
    elif guard.get("enabled", True):
        handlers = {"pre-write": pre_write, "pre-bash": pre_bash, "post-bash": post_bash}
        if mode in handlers:
            handlers[mode](event, project, guard)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        pass  # a broken guard must never block work
