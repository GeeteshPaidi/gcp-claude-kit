"""Swap a workspace's hand-made Claude Code setup for the gcp kit, in one command.

    python install.py <profile> --project <workspace root>            # show the plan, change nothing
    python install.py <profile> --project <workspace root> --apply    # do it
    python install.py --undo --project <workspace root>               # put the last run back

Profiles: cvpr_2027, PL, sarvam. Old files are moved to .claude/_retired/<time>/ (never deleted), the original
settings.json is backed up there, and a manifest lets --undo restore everything. Run it from a permanent copy of
this repo (a git clone): Claude Code reads the plugins straight from this folder, so `git pull` updates them.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

KIT = Path(__file__).resolve().parent

# what each workspace had before the kit; paths under "retire" are relative to <project>/.claude,
# paths under "retire_config" to the account's config folder (CLAUDE_CONFIG_DIR or ~/.claude)
PROFILES = {
    "cvpr_2027": {
        "retire": [
            "agents/code-cleaner.md",
            "agents/regression-guard.md",
            "agents/repo-janitor.md",
            "agents/theory-reviewer.md",
            "agents/gpu-perf-auditor.md",
            "skills/log",
            "skills/review",
            "skills/status",
            "skills/preflight",
            "hooks/context.sh",
            "hooks/guard.py",
            "hooks/statusline.sh",
        ],
        "copy": ["kit.json", "rules-card.md"],
        "drop_settings": ["hooks"],
        "statusline": True,
        "global_claude_md": True,
        "plugins": {"gcp": "user", "gcp-research": "project"},
    },
    "PL": {
        "retire": [
            "hooks/prompt-reminder.sh",
            "hooks/reassert-rules-after-compact.sh",
            "agents/tracker-cleanup.md",
            "skills/format-file",
        ],
        "copy": ["kit.json", "rules-card.md"],
        "drop_settings": ["hooks"],
        "statusline": False,
        "global_claude_md": True,
        "plugins": {"gcp": "user", "gcp-prod": "project"},
    },
    "sarvam": {
        # shared server account: its own guard stays, and no global CLAUDE.md that teammates' sessions would load
        "retire_config": ["agents/search.md", "agents/web-lookup.md"],
        "copy": ["kit.json"],
        "drop_settings": [],
        "statusline": False,
        "global_claude_md": False,
        "plugins": {"gcp": "user"},
    },
}


PROJECT: Path | None = None


def config_dir() -> Path:
    """The account's config folder: CLAUDE_CONFIG_DIR, else the workspace's own .claude when it holds the login
    (as on the lab server), else ~/.claude."""
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        return Path(os.environ["CLAUDE_CONFIG_DIR"]).expanduser().resolve()
    if PROJECT and (PROJECT / ".claude" / ".credentials.json").exists():
        return (PROJECT / ".claude").resolve()
    return (Path.home() / ".claude").resolve()


class Plan:
    """Collects the steps, prints them, and (with apply) carries them out while recording a manifest."""

    def __init__(self, project: Path, apply: bool):
        self.project, self.apply = project, apply
        self.stamp = time.strftime("%Y%m%d-%H%M%S")
        self.retired = project / ".claude" / "_retired" / self.stamp
        self.manifest: list[dict] = []

    def say(self, text: str) -> None:
        print(("  done  " if self.apply else "  plan  ") + text)

    def retire(self, path: Path) -> None:
        """Move an old file or folder into the _retired folder, keeping its location in the name."""
        if not path.exists():
            return
        try:
            name = path.relative_to(self.project)
        except ValueError:
            name = Path("account-config") / path.relative_to(config_dir())
        target = self.retired / name
        self.say(f"retire {path}")
        if self.apply:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(path), str(target))
            self.manifest.append({"op": "move", "src": str(path), "dst": str(target)})

    def put(self, source: Path, target: Path, data: bytes | None = None) -> None:
        """Copy a kit file (or ``data`` in its place) into position, retiring whatever was there first."""
        data = source.read_bytes() if data is None else data
        if target.exists() and target.read_bytes() == data:
            return
        self.retire(target)
        self.say(f"add    {target}")
        if self.apply:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            self.manifest.append({"op": "add", "dst": str(target)})

    def edit_settings(self, drop: list[str], statusline: str | None) -> None:
        """Remove old hook blocks from the project's settings.json and point the status line at the kit's."""
        path = self.project / ".claude" / "settings.json"
        try:
            settings = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        except Exception as error:
            print(f"  skip   {path}: not valid JSON ({error}); edit it by hand")
            return
        changed = {k: settings.pop(k) for k in drop if k in settings}
        if statusline:
            settings["statusLine"] = {"type": "command", "command": statusline, "refreshInterval": 30}
        if not changed and not statusline:
            return
        self.say(
            f"edit   {path}: remove {', '.join(changed) or 'nothing'}" + (", set statusLine" if statusline else "")
        )
        if self.apply:
            backup = self.retired / "settings.json.before"
            backup.parent.mkdir(parents=True, exist_ok=True)
            if path.exists():
                shutil.copy2(path, backup)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
            self.manifest.append({"op": "settings", "dst": str(path), "backup": str(backup) if backup.exists() else ""})

    def claude(self, *args: str) -> None:
        """Run one Claude Code CLI command; on failure, say what to type instead."""
        line = "claude " + " ".join(args)
        self.say(line)
        if not self.apply:
            return
        exe = shutil.which("claude")
        env = {**os.environ, "CLAUDE_CONFIG_DIR": str(config_dir())}
        result = (
            subprocess.run([exe, *args], cwd=self.project, capture_output=True, text=True, env=env) if exe else None
        )
        if not result or result.returncode != 0:
            detail = (result.stderr or result.stdout).strip().splitlines()[-1:] if result else ["claude not on PATH"]
            print(f"  NOTE   that failed ({' '.join(detail)}); run it yourself from {self.project}")

    def save(self) -> None:
        if self.apply and self.manifest:
            self.retired.mkdir(parents=True, exist_ok=True)
            (self.retired / "manifest.json").write_text(json.dumps(self.manifest, indent=1), encoding="utf-8")


def install(profile_name: str, project: Path, apply: bool) -> None:
    profile = PROFILES[profile_name]
    source = KIT / "projects" / profile_name
    conf = config_dir()
    plan = Plan(project, apply)
    print(f"{'Installing' if apply else 'Plan for'} {profile_name} in {project} (account config: {conf})")

    for rel in profile.get("retire", []):
        plan.retire(project / ".claude" / rel)
    for rel in profile.get("retire_config", []):
        plan.retire(conf / rel)
    for name in profile["copy"]:
        data = None
        if name == "kit.json":
            # record where this repo lives so /gcp:retro can commit approved fixes back to it
            config = json.loads((source / name).read_text(encoding="utf-8"))
            config["kit_repo"] = str(KIT)
            data = (json.dumps(config, indent=2) + "\n").encode("utf-8")
        plan.put(source / name, project / ".claude" / name, data)
    if profile["global_claude_md"]:
        plan.put(KIT / "global" / "CLAUDE.md", conf / "CLAUDE.md")
    statusline = None
    if profile["statusline"]:
        plan.put(KIT / "global" / "statusline.py", conf / "statusline.py")
        statusline = f'python3 "{conf / "statusline.py"}"'
    plan.edit_settings(profile["drop_settings"], statusline)

    plan.claude("plugin", "marketplace", "add", str(KIT))
    plan.claude("plugin", "marketplace", "update", "gcp-claude-kit")
    for plugin, scope in profile["plugins"].items():
        plan.claude("plugin", "install", f"{plugin}@gcp-claude-kit", "--scope", scope)
    plan.save()

    if apply:
        print(
            f"\nDone. Old files are in {plan.retired}. Start a new Claude Code session in {project};"
            " the STATE block should appear. Undo: python install.py --undo --project " + str(project)
        )
    else:
        print("\nNothing changed. Add --apply to do this.")


def undo(project: Path) -> None:
    """Reverse the latest run: remove added files, move retired ones back, restore settings.json."""
    runs = sorted((project / ".claude" / "_retired").glob("*/manifest.json"))
    if not runs:
        print("no install to undo")
        return
    manifest = json.loads(runs[-1].read_text(encoding="utf-8"))
    for step in reversed(manifest):
        if step["op"] == "add":
            Path(step["dst"]).unlink(missing_ok=True)
        elif step["op"] == "move":
            Path(step["src"]).parent.mkdir(parents=True, exist_ok=True)
            shutil.move(step["dst"], step["src"])
        elif step["op"] == "settings":
            if step["backup"]:
                shutil.copy2(step["backup"], step["dst"])
            else:
                Path(step["dst"]).unlink(missing_ok=True)
        print(f"  undone {step['op']} {step.get('src') or step['dst']}")
    runs[-1].rename(runs[-1].with_name("manifest.undone.json"))
    print("Files restored. Plugins stay installed: remove them with `claude plugin uninstall <name>@gcp-claude-kit`.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("profile", nargs="?", choices=sorted(PROFILES))
    parser.add_argument("--project", required=True, help="workspace root: the folder that holds .claude/")
    parser.add_argument("--apply", action="store_true", help="make the changes (default: only show them)")
    parser.add_argument("--undo", action="store_true", help="reverse the latest --apply in this workspace")
    args = parser.parse_args()
    global PROJECT
    project = PROJECT = Path(args.project).expanduser().resolve()
    if not project.is_dir():
        print(f"not a folder: {project}")
        return 2
    if args.undo:
        undo(project)
    elif args.profile:
        install(args.profile, project, args.apply)
    else:
        parser.error("give a profile, or --undo")
    return 0


if __name__ == "__main__":
    sys.exit(main())
