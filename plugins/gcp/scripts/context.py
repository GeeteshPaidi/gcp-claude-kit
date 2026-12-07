"""Context hooks: live state at session start, a rules card on every prompt, standing rules again after compaction.

Usage: ``context.py session | prompt | compact`` with the hook JSON on stdin. Everything project-specific comes from
``<root>/.claude/kit.json`` (keys ``state``, ``rules_card``, ``prompt_commands``, ``compact_reinject``) and from the
``kit.json`` of each sub-project folder (same keys, plus ``active``).
"""

from __future__ import annotations

import sys
from pathlib import Path

from kitlib import emit, get, git, load_config, project_dir, read_event, run, subproject_of, subprojects

MAX_FILE_CHARS = 20000
MAX_CARD_CHARS = 3000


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
    return ["\n".join(lines)] if len(lines) > 1 else []


def open_items(path: Path) -> int | None:
    """Number of unticked ``- [ ]`` lines in a tracker, or None if the file is missing."""
    if not path.is_file():
        return None
    return sum(
        line.lstrip().startswith("- [ ]") for line in path.read_text(encoding="utf-8", errors="replace").splitlines()
    )


def subproject_lines(project: Path) -> list[str]:
    """One line per sub-project (open tracker items, inactive mark) plus its own ``state`` commands.

    Parameters:
    -----------
    project : Path
        workspace root; every command runs from here
    """
    lines = []
    for name, config, _ in subprojects(project):
        tracker = get(config, "tracker.path", f"{name}/TRACKER.md")
        count = open_items(project / tracker)
        items = f"{count} open items in {tracker}" if count is not None else f"no {tracker}"
        lines.append(f"- {name}{'' if config.get('active', True) else ' (inactive)'}: {items}")
        for item in get(config, "state", []):
            lines.append(f"  - {item.get('label', item.get('cmd', '?'))}: {run(item.get('cmd', ''), project)}")
    return ["\n".join(["PROJECTS"] + lines)] if lines else []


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


def reinject_entries(event: dict, project: Path, root: dict) -> list[tuple[Path, dict]]:
    """(file, entry) pairs to restate: the root's ``compact_reinject`` (default the nearest CLAUDE.md), then each
    active sub-project's (default its CLAUDE.md); a file named twice is kept once."""
    pairs = []
    cwd = Path(event.get("cwd") or project).resolve()
    # inside a sub-project its own CLAUDE.md comes below; the root default must still find the workspace's
    start = project if subproject_of(cwd, project) else cwd
    for entry in get(root, "compact_reinject", [{"file": None}]):
        name = entry.get("file")
        path = project / name if name else nearest_claude_md(start, project)
        pairs.append((path, entry))
    for name, config, _ in subprojects(project):
        if config.get("active", True):
            for entry in get(config, "compact_reinject", [{"file": f"{name}/CLAUDE.md"}]):
                pairs.append((project / entry["file"] if entry.get("file") else None, entry))
    seen, out = set(), []
    for path, entry in pairs:
        key = (str(path.resolve()) if path else None, entry.get("from"), entry.get("to"))
        if path and key not in seen:
            seen.add(key)
            out.append((path, entry))
    return out


def reinjected(event: dict, project: Path, root: dict) -> list[str]:
    """Text of every file (or section) ``reinject_entries`` names."""
    blocks = []
    for path, entry in reinject_entries(event, project, root):
        if not path.is_file():
            continue
        text = section(path.read_text(encoding="utf-8", errors="replace"), entry.get("from"), entry.get("to"))
        if text.strip():
            blocks.append(f"--- {path} ---\n{text[:MAX_FILE_CHARS]}")
    return blocks


def rules_cards(project: Path, root: dict, focused: dict) -> list[str]:
    """The root rules card, plus the sub-project's card when the session works inside one that has its own."""
    names = [get(root, "rules_card"), get(focused, "rules_card")]
    cards = []
    for name in dict.fromkeys(n for n in names if n):
        if (project / name).is_file():
            cards.append((project / name).read_text(encoding="utf-8", errors="replace").strip()[:MAX_CARD_CHARS])
    return cards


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
    focused = load_config(project, event.get("cwd"))[0] if subproject_of(event.get("cwd"), project) else config
    notes = [f"gcp kit: {error}"] if error else []
    state = state_note(project, config) + state_lines(project, config) + subproject_lines(project)

    if mode == "session":
        emit("SessionStart", "\n\n".join(notes + state))
    elif mode == "prompt":
        parts = notes + rules_cards(project, config, focused)
        parts += [run(cmd, project) for cmd in get(focused, "prompt_commands", [])]
        emit("UserPromptSubmit", "\n".join(p for p in parts if p and p != "(no output)"))
    elif mode == "compact":
        blocks = reinjected(event, project, config)
        head = (
            "The context was just compacted. These standing rules are restated in full because compaction "
            "summaries tend to drop them. Keep following them exactly."
        )
        emit("SessionStart", "\n\n".join(notes + ([head] + blocks if blocks else []) + state))


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        pass  # a broken context hook must never block work
