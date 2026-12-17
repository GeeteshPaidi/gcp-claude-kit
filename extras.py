"""Third-party extras for install.py: rtk, visual-explainer and archify.

Nothing here is copied into the kit: each step calls the tool's own installer, points it at the account's config
folder, and records what --undo needs. install.py passes its ``Plan`` in, so every step also shows in the dry run.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

RTK_HOOK = "rtk hook claude"
RTK_INSTALL = "curl -fsSL https://raw.githubusercontent.com/rtk-ai/rtk/master/install.sh | sh"
CARD_LINE = "- If rtk is active: `rtk bypass <command>` gives the full raw output (e.g. a whole traceback)."
VISUAL_EXPLAINER = "visual-explainer@visual-explainer-marketplace"
ARCHIFY_SOURCE = "tt-a1i/archify"
# the `skills` command line tool refuses older versions
MIN_NODE = (22, 20)


def run(conf: Path, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess | None:
    """Run a tool with CLAUDE_CONFIG_DIR set to the account's config folder; None when it is missing or hangs.

    Parameters:
    -----------
    conf : Path
        the account's config folder
    args : str
        program name and its arguments
    cwd : Path | None
        folder to run in
    """
    exe = shutil.which(args[0])
    if not exe:
        return None
    env = {**os.environ, "CLAUDE_CONFIG_DIR": str(conf)}
    try:
        return subprocess.run(
            [exe, *args[1:]],
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=600,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def read_settings(path: Path) -> dict:
    """Parsed settings.json, or an empty dict when it is missing or broken."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


# rtk #


def split_rtk(hooks: dict) -> tuple[dict, dict]:
    """Split a settings ``hooks`` block into (only the rtk hook, everything else), without empty leftovers."""
    kept, rest = {}, {}
    for event, blocks in hooks.items() if isinstance(hooks, dict) else ():
        for block in blocks if isinstance(blocks, list) else ():
            entries = (block.get("hooks") or []) if isinstance(block, dict) else []
            for target, wanted in ((kept, True), (rest, False)):
                part = [h for h in entries if (isinstance(h, dict) and h.get("command") == RTK_HOOK) is wanted]
                if part:
                    target.setdefault(event, []).append({**block, "hooks": part})
    return kept, rest


def has_rtk_hook(settings_file: Path) -> bool:
    return bool(split_rtk(read_settings(settings_file).get("hooks") or {})[0])


def remove_rtk_hook(settings_file: Path) -> None:
    """Take only the rtk hook out of a settings.json (``rtk init --uninstall`` would also clean other editors)."""
    settings = read_settings(settings_file)
    kept, rest = split_rtk(settings.get("hooks") or {})
    if not kept:
        return
    settings.pop("hooks")
    if rest:
        settings["hooks"] = rest
    settings_file.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")


def add_rtk(plan, conf: Path) -> bool:
    """Register the rtk hook in the account's settings.json; False when rtk is missing or the hook did not land.

    Parameters:
    -----------
    plan : install.Plan
        collects the steps and the undo manifest
    """
    gain = run(conf, "rtk", "gain")
    if gain is None or gain.returncode != 0:
        print("  skip   rtk: `rtk gain` does not work here. Install it (your own user folder, no sudo), then re-run:")
        print(f"           {RTK_INSTALL}" + ("   (in Git Bash)" if os.name == "nt" else ""))
        if os.name == "nt":
            print("           or: winget install rtk-ai.rtk")
        print("         and check that ~/.local/bin is on PATH and `rtk gain` prints a summary.")
        if gain is not None:
            print("         The `rtk` found here may be another project (Rust Type Kit): `cargo uninstall rtk` first.")
        print("         Never `cargo install rtk`: that name on crates.io is Rust Type Kit, not this tool.")
        return False
    version = run(conf, "rtk", "--version").stdout.strip()
    target, fallback = conf / "settings.json", Path.home() / ".claude" / "settings.json"
    if has_rtk_hook(target):
        print(f"  keep   {target} ({version} hook already there)")
        return True
    backup = target.with_name("settings.json.bak")
    had_backup, in_home_before = backup.exists(), has_rtk_hook(fallback)
    # without --auto-patch rtk asks, and with no terminal to ask in it answers "no" and adds nothing
    if not plan.command("rtk", "init", "-g", "--hook-only", "--auto-patch"):
        return False
    if not plan.apply:
        print(f"         ({version}; the hook goes into {target})")
        return True
    if not has_rtk_hook(target):
        if not has_rtk_hook(fallback):
            print(f"  NOTE   rtk added no hook to {target}; run `rtk init -g --hook-only` yourself and check")
            return False
        # versions that ignore CLAUDE_CONFIG_DIR write to ~/.claude, which this account does not read
        settings = read_settings(target)
        block = {"matcher": "Bash", "hooks": [{"type": "command", "command": RTK_HOOK}]}
        settings.setdefault("hooks", {}).setdefault("PreToolUse", []).append(block)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
        if not in_home_before:
            remove_rtk_hook(fallback)
        print(f"  NOTE   rtk wrote its hook to {fallback}; moved it to {target}")
    plan.manifest.append({"op": "rtk-hook", "dst": str(target), "version": version})
    if backup.exists() and not had_backup:
        plan.manifest.append({"op": "add", "dst": str(backup)})
    print(f"  done   {version} hook is in {target}")
    return True


def add_card_line(plan, card: Path) -> None:
    """Add the ``rtk bypass`` line to an existing rules card that lacks it: with --hook-only nothing else tells
    Claude how to get raw output."""
    text = card.read_bytes() if card.exists() else b""
    if text and b"rtk bypass" not in text:
        plan.put(None, card, text.rstrip() + b"\n" + CARD_LINE.encode("utf-8") + b"\n")


# visual-explainer #


def plugin_version(conf: Path, plugin: str) -> str:
    """Installed version of a Claude Code plugin, or "unknown"."""
    listed = run(conf, "claude", "plugin", "list", "--json")
    try:
        return next(p["version"] for p in json.loads(listed.stdout) if p["id"] == plugin)
    except (AttributeError, KeyError, StopIteration, TypeError, ValueError):
        return "unknown"


def add_visual_explainer(plan, conf: Path) -> None:
    """Install the visual-explainer plugin and check that its pages land outside any git repo."""
    if sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        print("  skip   visual-explainer: no display here, and its pages need a browser (laptop only)")
        return
    ok = plan.command("claude", "plugin", "marketplace", "add", "nicobailon/visual-explainer")
    ok = ok and plan.command("claude", "plugin", "install", VISUAL_EXPLAINER)
    pages = Path.home() / ".agents" / "diagrams"
    print(f"         (its pages go to {pages})")
    inside = run(conf, "git", "-C", str(Path.home()), "rev-parse", "--show-toplevel")
    if inside is not None and inside.returncode == 0:
        print(f"  NOTE   {pages} is inside the git repo {inside.stdout.strip()}: add .agents/ to its .gitignore")
    if plan.apply and ok:
        version = plugin_version(conf, VISUAL_EXPLAINER)
        plan.manifest.append({"op": "plugin", "dst": VISUAL_EXPLAINER, "version": version})
        print(f"  done   visual-explainer {version}")


# archify #


def add_archify(plan, conf: Path) -> None:
    """Install the archify skill into the account's skills folder."""
    target = conf / "skills" / "archify"
    if target.exists():
        print(f"  keep   {target} (update it with `npx skills update archify --global`)")
        return
    node = run(conf, "node", "--version")
    found = re.match(r"v(\d+)\.(\d+)", node.stdout) if node else None
    if not found or tuple(map(int, found.groups())) < MIN_NODE or not shutil.which("npx"):
        need = ".".join(map(str, MIN_NODE))
        print(
            f"  skip   archify: needs Node {need} or newer with npx (found {node.stdout.strip() if node else 'none'})"
        )
        return
    flags = ("--agent", "claude-code", "--global", "--copy", "--yes")
    ok = plan.command("npx", "-y", "skills", "add", ARCHIFY_SOURCE, "--skill", "archify", *flags)
    if not plan.apply:
        print(f"         (the skill goes into {target})")
    elif ok and not target.is_dir():
        print(f"  NOTE   archify did not land in {target}; look in {Path.home() / '.claude' / 'skills'}")
    elif ok:
        version = read_settings(target / "package.json").get("version", "unknown")
        plan.manifest.append({"op": "skill", "dst": str(target), "version": version})
        print(f"  done   archify {version} is in {target}")


# undo #


def undo(step: dict) -> str:
    """Reverse one extras step; returns "" when done, else what is left and the command that removes it."""
    if step["op"] == "rtk-hook":
        remove_rtk_hook(Path(step["dst"]))
        return ""
    if step["op"] == "skill":
        target = Path(step["dst"])
        flags = ("--agent", "claude-code", "--global", "--yes")
        run(target.parent.parent, "npx", "-y", "skills", "remove", target.name, *flags)
        return f"{target}: delete that folder to remove it" if target.exists() else ""
    if step["op"] == "plugin":
        name, marketplace = step["dst"].split("@")
        remove = f"claude plugin uninstall {step['dst']}, then claude plugin marketplace remove {marketplace}"
        return f"{name} {step['version']}. To remove it: {remove}"
    return f"unknown step {step['op']}"
