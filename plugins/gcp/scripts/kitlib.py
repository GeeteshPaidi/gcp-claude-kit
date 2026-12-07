"""Shared helpers for the gcp hooks: find the project, read its kit.json files, run small commands.

A workspace has one root config, ``<root>/.claude/kit.json``. Any top-level folder holding its own ``kit.json`` is a
sub-project (e.g. one paper of several): its values override the root's for work inside that folder, and its paths
are written relative to the workspace root like the root's.
"""

from __future__ import annotations

import fnmatch
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

CONFIG_NAME = ".claude/kit.json"
SUB_CONFIG_NAME = "kit.json"
# guard lists that add up across the root and every sub-project, so a rule holds wherever a command starts
GUARD_UNION_KEYS = ("frozen", "protected", "ask", "layout", "protected_branches", "write_blocked_branches")


def read_event() -> dict:
    """Hook input JSON from stdin, or an empty dict if there is none."""
    try:
        return json.load(sys.stdin)
    except Exception:
        return {}


def project_dir(event: dict) -> Path:
    """Project root: CLAUDE_PROJECT_DIR when Claude Code sets it, else the session cwd."""
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()).resolve()


def _read_json(path: Path, label: str) -> tuple[dict, str]:
    """Parsed JSON object at ``path`` and an error message ("" if fine); a missing file is an empty dict."""
    if not path.is_file():
        return {}, ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return (data, "") if isinstance(data, dict) else ({}, f"{label} is not a JSON object; ignored")
    except Exception as error:
        return {}, f"{label} could not be read ({error}); running with defaults"


def _merge(base: dict, over: dict) -> dict:
    """Deep merge: nested dicts merge key by key, anything else in ``over`` replaces the value in ``base``."""
    out = dict(base)
    for key, value in over.items():
        out[key] = _merge(out[key], value) if isinstance(value, dict) and isinstance(out.get(key), dict) else value
    return out


def subprojects(project: Path) -> list[tuple[str, dict, str]]:
    """List every top-level sub-project folder as (folder name, parsed kit.json, error or ""), sorted by name.

    Parameters:
    -----------
    project : Path
        workspace root
    """
    found = []
    try:
        folders = sorted(p for p in project.iterdir() if p.is_dir() and not p.name.startswith("."))
    except OSError:
        return []
    for folder in folders:
        if (folder / SUB_CONFIG_NAME).is_file():
            config, error = _read_json(folder / SUB_CONFIG_NAME, f"{folder.name}/{SUB_CONFIG_NAME}")
            found.append((folder.name, config, error))
    return found


def subproject_of(path: Path | str | None, project: Path) -> str | None:
    """Name of the sub-project folder that ``path`` lies in, or None (outside, at the root, or not a sub-project)."""
    if not path:
        return None
    parts = rel_parts(Path(path), project)
    if not parts or parts[0].startswith("."):
        return None
    return parts[0] if (project / parts[0] / SUB_CONFIG_NAME).is_file() else None


def load_config(project: Path, focus: Path | str | None = None) -> tuple[dict, str]:
    """Root kit.json merged with the sub-project overlay that ``focus`` lies in, and an error message ("" if fine).

    Guard lists (``GUARD_UNION_KEYS``) are always the union over the root and every sub-project, so a frozen folder
    stays frozen whichever folder a command starts from. A missing file means all defaults.

    Parameters:
    -----------
    project : Path
        workspace root that may hold .claude/kit.json
    focus : Path | str | None
        file or folder being worked on; picks the sub-project overlay
    """
    config, error = _read_json(project / CONFIG_NAME, CONFIG_NAME)
    subs = subprojects(project)
    error = "; ".join(e for e in [error] + [sub_error for _, _, sub_error in subs] if e)
    name = subproject_of(focus, project)
    for sub_name, sub_config, _ in subs:
        if sub_name == name:
            config = _merge(config, {k: v for k, v in sub_config.items() if k != "guard"})
    guard = config.get("guard") or {}
    guard = dict(guard) if isinstance(guard, dict) else {}
    problems = (
        [] if isinstance(config.get("guard") or {}, dict) else [f"{CONFIG_NAME}: guard is not an object; ignored"]
    )
    for sub_name, sub_config, _ in subs:
        sub_guard = sub_config.get("guard") or {}
        if not isinstance(sub_guard, dict):
            problems.append(f"{sub_name}/{SUB_CONFIG_NAME}: guard is not an object; ignored")
            continue
        for key in GUARD_UNION_KEYS:
            if isinstance(sub_guard.get(key), list):
                guard[key] = list(guard.get(key) or []) + sub_guard[key]
    error = "; ".join([error] * bool(error) + problems)
    if guard:
        config["guard"] = guard
    return config, error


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
    """The first pattern (``data``, ``paper_a/splits``, ``results*``) that ``parts`` lies inside, else None."""
    for pattern in patterns:
        pattern_parts = Path(pattern).parts
        if len(parts) >= len(pattern_parts) and all(
            fnmatch.fnmatch(part, want) for part, want in zip(parts, pattern_parts)
        ):
            return pattern
    return None
