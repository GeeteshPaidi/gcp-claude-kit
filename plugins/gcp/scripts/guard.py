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

# built-in rules: (pattern, what the command does, what can go wrong); kit.json "guard.defaults": false turns them off
DEFAULT_RULES = [
    (
        r"\bgit\s+push\b.*\s(-f|--force|--force-with-lease)\b",
        "force-push: replace the branch on the remote with the local one",
        "commits that exist only on the remote are lost, for everyone who uses it",
    ),
    (
        r"\bgit\s+reset\s+(.*\s)?--hard\b",
        "reset the checkout to a commit (git reset --hard)",
        "edits that are not committed are lost",
    ),
    (
        r"\bgit\s+clean\s+-\w*f",
        "delete files git does not track (git clean -f)",
        "new files that were never committed are lost",
    ),
    (
        r"\bgit\s+stash\s+(drop|clear)\b",
        "delete stashed changes (git stash drop/clear)",
        "the changes saved in the stash are lost",
    ),
    (
        r"\b(pkill|killall)\b|(?i:\bstop-process\b(?!.*\s-id\b)|\btaskkill\b.*\s/+im\b)",
        "stop every process whose name matches a pattern",
        "it can also stop a long run, or someone else's process",
    ),
    (
        r"\btmux\s+kill-(window|session|pane|server)\b",
        "close a tmux window, pane or session",
        "whatever is still running in it stops",
    ),
]
# these only print, search or store text: a risky command quoted in their arguments is not run
TEXT_ONLY = {"echo", "printf", "grep", "egrep", "fgrep", "rg", "gh", "#", "write-output", "write-host", "select-string"}
GIT_TEXT_ONLY = {"commit", "log", "grep", "show"}
# these can run text they are given, so nothing in the command is treated as plain text
RUNNERS = re.compile(
    r"((ba|z|da|fi|pw)?sh|powershell|cmd|iex|invoke-expression|start-process|eval|exec|source|ssh|wsl|xargs|parallel"
    r"|python[\d.]*|py|node|perl|ruby)(\.exe)?",
    re.IGNORECASE,
)
# PowerShell's names for a delete; "rm" is one of them too
PS_DELETE = {"remove-item", "rm", "ri", "del", "erase", "rd", "rmdir"}
SEPARATORS = {"&&", "||", ";", "|", "&", "(", ")"}


def confirm(what: str, risk: str = "", part: str = "") -> None:
    """Ask the person in plain words: what would happen, what can go wrong, and the one part of the command that does
    it (the prompt itself already shows the full script).

    Parameters:
    -----------
    what : str
        the effect, worded to follow "Claude wants to"
    risk : str
        what could be lost or broken
    part : str
        the piece of the command that triggered the question
    """
    part = " ".join(part.split())
    lines = [f"Claude wants to {what}."]
    if risk:
        lines.append(f"Risk: {risk}.")
    if part:
        lines.append(f"The part that does it: {part[:160]}{'...' if len(part) > 160 else ''}")
    ask("\n".join(lines))


def strip_rtk(argv: list[str]) -> list[str]:
    """The command behind an ``rtk`` prefix (``rtk git push``, ``rtk bypass rm -r x``), so every rule sees the real
    program; other commands come back unchanged."""
    if os.path.basename(argv[0]) not in ("rtk", "rtk.exe"):
        return argv
    rest = argv[1:]
    for wrapper in ((), ("bypass", "proxy", "run", "err", "test", "summary")):
        if rest and rest[0] in wrapper:
            rest = rest[1:]
        while rest and rest[0].startswith("-"):
            rest = rest[1:]
    return rest or argv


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
    # newlines are gone by now, so a "#" would hide every later command
    lexer.commenters = ""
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
                argv = strip_rtk([os.path.expanduser(t) for t in current])
                out.append((folder, argv))
                if argv[0].lower() in ("cd", "set-location", "sl") and len(argv) > 1:
                    folder = (folder / argv[1]).resolve()
            current = []
        else:
            current.append(token)
    return out


def git_args(argv: list[str], folder: Path) -> tuple[list[str], Path]:
    """Git subcommand with its arguments, and the folder it acts on (global options such as ``-C`` taken off)."""
    rest, where = argv[1:], folder
    while rest and rest[0].startswith("-"):
        if rest[0] == "-C" and len(rest) > 1:
            where, rest = (folder / rest[1]).resolve(), rest[2:]
        elif rest[0] == "-c" and len(rest) > 1:
            rest = rest[2:]
        else:
            rest = rest[1:]
    return rest, where


def runnable_parts(command: str, cwd: Path) -> list[str]:
    """The simple commands in ``command`` that the built-in rules should look at.

    Text that is only printed, searched or stored (a commit message, a grep pattern, a heredoc) is left out, so
    mentioning ``pkill`` does not prompt. When the text could still be run (a shell, ssh, ``$(...)``), or the quoting
    cannot be read, the whole command is returned instead.
    """
    # the usual commit-message form: a quoted heredoc printed by cat is plain text
    plain = re.sub(r"\$\(\s*cat <<-?\s*(['\"])(\w+)\1\n.*?\n\s*\2\s*\)", "TEXT", command, flags=re.S)
    if re.search(r"\$\(|`|<\(", plain):
        return [command]
    try:
        shlex.split(re.sub(r"<<-?\s*['\"]?(\w+)['\"]?[^\n]*\n.*?\n\s*\1\s*(\n|$)", "\n", plain, flags=re.S))
    except ValueError:
        return [command]
    parts = []
    for folder, argv in segments(plain, cwd):
        # any position, not only the first: sudo, timeout and env come before the real program
        if argv[0] == "." or any(RUNNERS.fullmatch(os.path.basename(token)) for token in argv):
            return [command]
        program = os.path.basename(argv[0]).lower()
        if program in ("git", "git.exe"):
            argv = ["git", *git_args(argv, folder)[0]]
            if argv[1:] and argv[1] in GIT_TEXT_ONLY:
                continue
        if program not in TEXT_ONLY:
            parts.append(" ".join(argv))
    return parts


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
        confirm(
            f"delete {', '.join(hits)} and everything inside",
            "deleted files cannot be brought back, and this folder is marked protected (kit.json guard.protected)",
            " ".join(argv),
        )


def powershell_as_shell(command: str) -> str:
    """PowerShell text in the form ``segments`` reads: ``/`` in paths, no line continuations, script blocks split."""
    return re.sub(r"[{}]", " ; ", command.replace("`\r\n", " ").replace("`\n", " ").replace("\\", "/"))


def check_remove_item(argv: list[str], folder: Path, project: Path, protected: list[str]) -> None:
    """Hand a recursive PowerShell delete (``Remove-Item -Recurse a, b``) to ``check_rm`` in its ``rm -r`` form."""
    if argv[0].lower() not in PS_DELETE:
        return
    # any prefix of -Recurse works; -Force alone also contains an "r", so check_rm cannot read these flags itself
    if any(re.fullmatch(r"-r(e(c(u(r(se?)?)?)?)?)?(:\$true)?", a, flags=re.IGNORECASE) for a in argv[1:]):
        targets = [t for a in argv[1:] if not a.startswith("-") for t in a.split(",") if t]
        check_rm(["rm", "-r", *targets], folder, project, protected)


def check_git(argv: list[str], folder: Path, branches: list[str]) -> None:
    """Ask before ``git commit/merge/push`` lands on a protected branch."""
    if os.path.basename(argv[0]) != "git" or not branches:
        return
    rest, where = git_args(argv, folder)
    if not rest or rest[0] not in ("commit", "merge", "push"):
        return
    current = git(where, "rev-parse", "--abbrev-ref", "HEAD")
    refs = [a for a in rest[1:] if not a.startswith("-")]
    to_protected = any(r.split(":")[-1] in branches for r in refs[1:])
    if (rest[0] in ("commit", "merge") and current in branches) or (
        rest[0] == "push" and (to_protected or (len(refs) <= 1 and current in branches))
    ):
        confirm(
            f"{rest[0]} directly on a protected branch ({current or 'target'})",
            "the change skips review; the usual way is a separate branch and a pull request",
            " ".join(argv),
        )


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
        confirm(
            f"edit {'/'.join(parts)}",
            f"{hit}/ is marked frozen (kit.json guard.frozen), so results that rely on it may change",
        )
    if why := layout_problem(path, project, guard.get("layout", [])):
        confirm(f"create {path.name}", why)
    blocked = guard.get("write_blocked_branches", [])
    if blocked:
        folder = path.parent
        while not folder.exists() and folder != folder.parent:
            folder = folder.parent
        branch = git(folder, "rev-parse", "--abbrev-ref", "HEAD")
        if branch in blocked:
            confirm(
                f"edit {path.name} while the checkout is on '{branch}'",
                "that branch is protected; the usual way is to edit on a separate branch (worktree)",
            )


def pre_bash(event: dict, project: Path, guard: dict) -> None:
    """Ask before shell commands with lasting effects, naming what they touch."""
    command = (event.get("tool_input") or {}).get("command", "")
    powershell = event.get("tool_name") == "PowerShell"
    if powershell:
        command = powershell_as_shell(command)
    agent = event.get("agent_type") or ""
    cwd = Path(event.get("cwd") or project)
    if guard.get("defaults", True):
        for part in runnable_parts(command, cwd):
            for pattern, what, risk in DEFAULT_RULES:
                if hit := re.search(pattern, part, flags=re.MULTILINE):
                    confirm(what, risk, part if len(part) <= 160 else hit.group())
    # project rules match the raw text: they may be about a file name or a redirect, not only a program
    for rule in guard.get("ask", []):
        if agent not in rule.get("exempt_agents", []):
            if hit := re.search(rule["pattern"], command, flags=re.MULTILINE):
                reason = rule.get("reason", "no reason given")
                confirm("run a command this project asks about", reason, hit.group())
    for folder, argv in segments(command, cwd):
        (check_remove_item if powershell else check_rm)(argv, folder, project, guard.get("protected", []))
        check_git(argv, folder, guard.get("protected_branches", []))
        if os.path.basename(argv[0]) == "mkdir":
            for target in (a for a in argv[1:] if not a.startswith("-")):
                if why := layout_problem(folder / target, project, guard.get("layout", [])):
                    confirm(f"create the folder {target}", why, " ".join(argv))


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
