"""Shared helpers for the gcp hooks: find the project, read its .claude/kit.json, run small commands."""

from __future__ import annotations

import fnmatch
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

CONFIG_NAME = ".claude/kit.json"


def read_event() -> dict:
    """Hook input JSON from stdin, or an empty dict if there is none."""
    try:
        return json.load(sys.stdin)
    except Exception:
        return {}


def project_dir(event: dict) -> Path:
    """Project root: CLAUDE_PROJECT_DIR when Claude Code sets it, else the session cwd."""
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()).resolve()


def load_config(project: Path) -> tuple[dict, str]:
    """Parsed kit.json and an error message ("" if fine); a missing file means all defaults.

    Parameters:
    -----------
    project : Path
        project root that may hold .claude/kit.json
    """
    path = project / CONFIG_NAME
    if not path.is_file():
        return {}, ""
    try:
        return json.loads(path.read_text(encoding="utf-8")), ""
    except Exception as error:
        return {}, f"{CONFIG_NAME} could not be read ({error}); running with defaults"


def get(config: dict, dotted: str, default=None):
    """Value at a dotted key such as ``guard.frozen``, or ``default`` when any part is missing."""
    node = config
    for key in dotted.split("."):
        if not isinstance(node, dict) or key not in node:
            return default
        node = node[key]
    return node


def emit(event_name: str, context: str) -> None:
    """Print extra context for Claude in the hook output format, then exit."""
    if context.strip():
        print(json.dumps({"hookSpecificOutput": {"hookEventName": event_name, "additionalContext": context}}))
    sys.exit(0)


def ask(reason: str) -> None:
    """Hand a tool call to the person for confirmation instead of running it silently."""
    decision = {"hookEventName": "PreToolUse", "permissionDecision": "ask", "permissionDecisionReason": reason}
    print(json.dumps({"hookSpecificOutput": decision}))
    sys.exit(0)


def run(command: str, cwd: Path, timeout: float = 5) -> str:
    """First lines of a shell command's output; never raises, so a broken command cannot break a hook.

    Parameters:
    -----------
    command : str
        shell command from kit.json
    cwd : Path
        folder to run it in, normally the project root
    timeout : float
        seconds before the command is abandoned
    """
    try:
        result = subprocess.run(command, shell=True, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        text = (result.stdout or result.stderr).strip()
    except subprocess.TimeoutExpired:
        return "(timed out)"
    except Exception as error:
        return f"(failed: {error})"
    return text[:600] or "(no output)"


def git(folder: Path, *args: str) -> str:
    """Stripped stdout of a git command, or "" when it fails."""
    try:
        result = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, timeout=10)
    except Exception:
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def resolve_tool(project: Path, configured: str | None, name: str) -> str | None:
    """Path of a tool: the kit.json value (relative to the project), else the one on PATH."""
    if configured:
        path = Path(os.path.expanduser(configured))
        path = path if path.is_absolute() else project / path
        if path.exists():
            return str(path)
    return shutil.which(name)


def rel_parts(path: Path, project: Path) -> tuple[str, ...] | None:
    """Path components of ``path`` relative to the project, or None if it lies outside."""
    try:
        return Path(os.path.abspath(path)).relative_to(project).parts
    except ValueError:
        return None


def under(parts: tuple[str, ...], patterns: list[str]) -> str | None:
    """The first pattern (``data``, ``cvpr_2027/splits``, ``results*``) that ``parts`` lies inside, else None."""
    for pattern in patterns:
        pattern_parts = Path(pattern).parts
        if len(parts) >= len(pattern_parts) and all(
            fnmatch.fnmatch(part, want) for part, want in zip(parts, pattern_parts)
        ):
            return pattern
    return None
