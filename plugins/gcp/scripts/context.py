"""Context hooks: live state at session start, a rules card on every prompt, standing rules again after compaction.

Usage: ``context.py session | prompt | compact`` with the hook JSON on stdin. Everything project-specific comes from
``<project>/.claude/kit.json`` (keys ``state``, ``rules_card``, ``prompt_commands``, ``compact_reinject``).
"""

from __future__ import annotations

import sys
from pathlib import Path

from kitlib import emit, get, git, load_config, project_dir, read_event, run

MAX_FILE_CHARS = 20000


def state_lines(project: Path, config: dict) -> list[str]:
    """One line per ``state`` command from kit.json, or a git summary when none are configured.

    Parameters:
    -----------
    project : Path
        project root; commands run from here
    config : dict
        parsed kit.json
    """
    commands = get(config, "state", [])
    lines = ["STATE"]
    for item in commands:
        lines.append(f"- {item.get('label', item.get('cmd', '?'))}: {run(item.get('cmd', ''), project)}")
    if not commands and git(project, "rev-parse", "--is-inside-work-tree"):
        dirty = git(project, "status", "--porcelain")
        unpushed = git(project, "rev-list", "--count", "@{u}..HEAD") or "?"
        branch = git(project, "rev-parse", "--abbrev-ref", "HEAD")
        lines.append(
            f"- git: branch {branch}, {len(dirty.splitlines())} uncommitted paths, {unpushed} unpushed commits"
        )
    return lines if len(lines) > 1 else []


def nearest_claude_md(start: Path, project: Path) -> Path | None:
    """CLAUDE.md in the session folder or the nearest parent up to the project root."""
    folder = start
    while True:
        if (folder / "CLAUDE.md").is_file():
            return folder / "CLAUDE.md"
        if folder == project or folder == folder.parent:
            return (project / "CLAUDE.md") if (project / "CLAUDE.md").is_file() else None
        folder = folder.parent


def section(text: str, start: str | None, stop: str | None) -> str:
    """Lines from the first one starting with ``start`` up to (not including) one starting with ``stop``."""
    if not start:
        return text
    out, keep = [], False
    for line in text.splitlines():
        if line.startswith(start):
            keep = True
        elif stop and line.startswith(stop):
            keep = False
        if keep:
            out.append(line)
    return "\n".join(out)


def reinjected(event: dict, project: Path, config: dict) -> list[str]:
    """Text of each ``compact_reinject`` entry; default is the nearest CLAUDE.md in full."""
    entries = get(config, "compact_reinject", [{"file": None}])
    blocks = []
    for entry in entries:
        name = entry.get("file")
        if name:
            path = project / name
        else:
            path = nearest_claude_md(Path(event.get("cwd") or project).resolve(), project)
        if not path or not path.is_file():
            continue
        text = section(path.read_text(encoding="utf-8", errors="replace"), entry.get("from"), entry.get("to"))
        if text.strip():
            blocks.append(f"--- {path} ---\n{text[:MAX_FILE_CHARS]}")
    return blocks


def state_note(project: Path, config: dict) -> list[str]:
    """The handoff note (``state_file`` in kit.json, default .claude/STATE.md) if it exists."""
    path = project / get(config, "state_file", ".claude/STATE.md")
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8", errors="replace").strip()[:MAX_FILE_CHARS]
    return [f"--- handoff note {path} (trust its verified facts; do not redo them) ---\n{text}"] if text else []


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else "prompt"
    event = read_event()
    project = project_dir(event)
    config, error = load_config(project)
    notes = [f"gcp kit: {error}"] if error else []

    if mode == "session":
        emit("SessionStart", "\n\n".join(notes + state_note(project, config) + state_lines(project, config)))
    elif mode == "prompt":
        parts = list(notes)
        card = get(config, "rules_card")
        if card and (project / card).is_file():
            parts.append((project / card).read_text(encoding="utf-8", errors="replace").strip()[:3000])
        parts += [run(cmd, project) for cmd in get(config, "prompt_commands", [])]
        emit("UserPromptSubmit", "\n".join(p for p in parts if p and p != "(no output)"))
    elif mode == "compact":
        blocks = reinjected(event, project, config)
        head = (
            "The context was just compacted. These standing rules are restated in full because compaction "
            "summaries tend to drop them. Keep following them exactly."
        )
        body = "\n\n".join(
            notes + ([head] + blocks if blocks else []) + state_note(project, config) + state_lines(project, config)
        )
        emit("SessionStart", body)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        pass  # a broken context hook must never block work
