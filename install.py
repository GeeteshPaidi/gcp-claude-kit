"""Put the gcp kit into a workspace, or add a sub-project to one, in one command.

    python install.py <research|prod> --project <root>              # show the plan, change nothing
    python install.py <research|prod> --project <root> --apply      # do it
    python install.py add-project <folder> --project <root> --apply  # scaffold a sub-project (paper, service, ...)
    python install.py --undo --project <root>                       # put the last run back

Every install also sets the answer-first output style (--no-output-style skips it). Third-party extras are opt-in:
--with-rtk, --with-visual-explainer, --with-archify (see extras.py and the README).

Profiles: research (gcp + gcp-research) and prod (gcp + gcp-prod). Hand-made agents and skills whose names clash
with the kit's, old hook blocks in settings.json and the scripts they call are moved to .claude/_retired/<time>/
(never deleted); a manifest lets --undo restore everything. An existing kit.json or rules card is kept. Run it from
a permanent copy of this repo (a git clone): Claude Code reads the plugins from this folder, so `git pull` updates.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

import extras

KIT = Path(__file__).resolve().parent
TEMPLATES = KIT / "templates"
PLUGINS = KIT / "plugins"

# every profile gets the core plugin at user scope and its add-on at project scope
PROFILES = {
    "research": {"plugins": {"gcp": "user", "gcp-research": "project"}, "template": "kit.research.json"},
    "prod": {"plugins": {"gcp": "user", "gcp-prod": "project"}, "template": "kit.prod.json"},
}

OUTPUT_STYLE = "answer-first"

PROJECT: Path | None = None


def config_dir() -> Path:
    """The account's config folder: CLAUDE_CONFIG_DIR, else the workspace's own .claude when it holds the login
    (as on a shared lab server), else ~/.claude."""
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        return Path(os.environ["CLAUDE_CONFIG_DIR"]).expanduser().resolve()
    if PROJECT and (PROJECT / ".claude" / ".credentials.json").exists():
        return (PROJECT / ".claude").resolve()
    return (Path.home() / ".claude").resolve()


class Plan:
    """Collects the steps, prints them, and (with apply) carries them out while recording a manifest."""

    def __init__(self, project: Path, apply: bool):
        self.project, self.apply = project, apply
        stamp, n = time.strftime("%Y%m%d-%H%M%S"), 1
        # one folder per run: two runs in the same second must not share (and overwrite) a manifest
        while (project / ".claude" / "_retired" / stamp).exists():
            stamp, n = f"{time.strftime('%Y%m%d-%H%M%S')}-{n:02d}", n + 1
        self.retired = project / ".claude" / "_retired" / stamp
        self.manifest: list[dict] = []
        self.added: set[Path] = set()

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

    def put(self, source: Path | None, target: Path, data: bytes | None = None) -> None:
        """Copy a kit file (or ``data`` in its place) into position, retiring whatever was there first."""
        data = source.read_bytes() if data is None else data
        # already in place counts as the kit's file too, so a later step does not retire it
        self.added.add(target)
        if target.exists() and target.read_bytes() == data:
            return
        self.retire(target)
        self.say(f"add    {target}")
        if self.apply:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            self.manifest.append({"op": "add", "dst": str(target)})

    def write_settings(self, path: Path, settings: dict, what: str) -> None:
        """Write the edited settings.json, keeping a backup of the original for --undo."""
        self.say(f"edit   {path}: {what}")
        if self.apply:
            backup = self.retired / "settings.json.before"
            backup.parent.mkdir(parents=True, exist_ok=True)
            if path.exists():
                shutil.copy2(path, backup)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
            self.manifest.append({"op": "settings", "dst": str(path), "backup": str(backup) if backup.exists() else ""})

    def set_key(self, path: Path, key: str, value: str) -> None:
        """Set one top-level key of a settings.json, recording the previous value. Only that key is restored by
        --undo, so settings Claude Code writes to the same file in the meantime survive."""
        try:
            settings = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        except Exception as error:
            print(f"  skip   {path}: not valid JSON ({error}); set {key} to {value} by hand")
            return
        if settings.get(key) == value:
            return
        self.say(f"edit   {path}: {key} {settings.get(key, '(not set)')} -> {value}")
        if self.apply:
            step = {"op": "key", "dst": str(path), "key": key, "new": value, "had": key in settings}
            self.manifest.append({**step, "old": settings.get(key)})
            settings[key] = value
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")

    def command(self, *args: str) -> bool:
        """Run one command line tool against the account config; on failure, say what to type instead.

        Parameters:
        -----------
        args : str
            program name and its arguments
        """
        self.say(" ".join(args))
        if not self.apply:
            return True
        result = extras.run(config_dir(), *args, cwd=self.project)
        if result is None or result.returncode != 0:
            detail = (result.stderr or result.stdout).strip().splitlines()[-1:] if result else [f"{args[0]} not found"]
            print(f"  NOTE   that failed ({' '.join(detail)}); run it yourself from {self.project}")
            return False
        return True

    def save(self) -> None:
        if self.apply and self.manifest:
            self.retired.mkdir(parents=True, exist_ok=True)
            (self.retired / "manifest.json").write_text(json.dumps(self.manifest, indent=1), encoding="utf-8")


# helpers #


def kit_names(plugins: list[str]) -> tuple[set[str], set[str]]:
    """Names of the agents and skills the given kit plugins provide."""
    agents, skills = set(), set()
    for plugin in plugins:
        agents |= {p.stem for p in (PLUGINS / plugin / "agents").glob("*.md")}
        skills |= {p.name for p in (PLUGINS / plugin / "skills").glob("*") if p.is_dir()}
    return agents, skills


def claude_files_in(command: str, project: Path) -> list[Path]:
    """Files under <project>/.claude that a hook or status-line command runs (e.g. .claude/hooks/guard.py)."""
    found = []
    for rel in re.findall(r"\.claude/[\w./-]+", command):
        path = project / rel
        if path.is_file() and path.name not in ("settings.json", "settings.local.json", "kit.json"):
            found.append(path)
    return found


def hook_commands(hooks: dict) -> list[str]:
    """Every command string in a settings.json ``hooks`` block (malformed entries are skipped)."""
    if not isinstance(hooks, dict):
        return []
    blocks = [b for value in hooks.values() if isinstance(value, list) for b in value if isinstance(b, dict)]
    return [h.get("command", "") for b in blocks for h in b.get("hooks") or [] if isinstance(h, dict)]


def retire_settings(plan: Plan, statusline: str | None) -> None:
    """Drop the old hook blocks (and the scripts they run) from the project's settings.json; point the status line
    at the kit's when asked."""
    path = plan.project / ".claude" / "settings.json"
    try:
        settings = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except Exception as error:
        print(f"  skip   {path}: not valid JSON ({error}); edit it by hand")
        return
    changes, old_files = [], []
    if settings.get("hooks"):
        # on a lab server this is also the account's settings.json, where the rtk hook lives: keep that one
        kept, old = extras.split_rtk(settings["hooks"])
        for command in hook_commands(old):
            print(f"  old hook: {command}")
            old_files += claude_files_in(command, plan.project)
        if old or not kept:
            settings.pop("hooks")
            if kept:
                settings["hooks"] = kept
            changes.append("remove hooks (the gcp plugin brings its own)")
    if statusline:
        old_files += claude_files_in((settings.get("statusLine") or {}).get("command", ""), plan.project)
        settings["statusLine"] = {"type": "command", "command": statusline, "refreshInterval": 30}
        changes.append("status line -> kit statusline.py")
    # a re-run whose old status line already runs the kit's statusline.py must not retire the copy just written
    for file in dict.fromkeys(f for f in old_files if f not in plan.added):
        plan.retire(file)
    if changes:
        plan.write_settings(path, settings, "; ".join(changes))


def kit_config(profile: dict, existing: Path) -> bytes | None:
    """kit.json to write: the profile template for a new workspace, the existing file with ``kit_repo`` set (so
    /gcp:retro can commit approved fixes back to this repo), or None when nothing changes."""
    if existing.is_file():
        try:
            config = json.loads(existing.read_text(encoding="utf-8"))
        except Exception as error:
            print(f"  keep   {existing} (not valid JSON: {error}; fix it by hand)")
            return None
        if config.get("kit_repo") == str(KIT):
            print(f"  keep   {existing}")
            return None
    else:
        config = json.loads((TEMPLATES / profile["template"]).read_text(encoding="utf-8"))
    config["kit_repo"] = str(KIT)
    return (json.dumps(config, indent=2) + "\n").encode("utf-8")


# commands #


def install(args: argparse.Namespace, project: Path) -> None:
    """Carry out (or only plan) one profile install with the flags given on the command line."""
    profile_name, apply = args.command, args.apply
    profile = PROFILES[profile_name]
    conf = config_dir()
    plan = Plan(project, apply)
    print(f"{'Installing' if apply else 'Plan for'} {profile_name} in {project} (account config: {conf})")

    agents, skills = kit_names(list(profile["plugins"]))
    for name in sorted(agents):
        plan.retire(project / ".claude" / "agents" / f"{name}.md")
    for name in sorted(skills):
        plan.retire(project / ".claude" / "skills" / name)

    kit_json = project / ".claude" / "kit.json"
    data = kit_config(profile, kit_json)
    if data is not None:
        plan.put(None, kit_json, data)
    try:
        card = json.loads(data if data is not None else kit_json.read_bytes()).get("rules_card")
    except Exception:
        card = None
    if card and not (project / card).exists():
        plan.put(TEMPLATES / "rules-card.md", project / card)
    elif card:
        print(f"  keep   {project / card}")

    if not args.no_global:
        plan.put(KIT / "global" / "CLAUDE.md", conf / "CLAUDE.md")
    if not args.no_output_style:
        plan.put(KIT / "global" / "output-styles" / f"{OUTPUT_STYLE}.md", conf / "output-styles" / f"{OUTPUT_STYLE}.md")
    command = None
    if args.statusline:
        plan.put(KIT / "global" / "statusline.py", conf / "statusline.py")
        command = f'python3 "{conf / "statusline.py"}"'
    retire_settings(plan, command)
    if not args.no_output_style:
        plan.set_key(conf / "settings.json", "outputStyle", OUTPUT_STYLE)
        for name in ("settings.json", "settings.local.json"):
            style = extras.read_settings(project / ".claude" / name).get("outputStyle")
            if style and style != OUTPUT_STYLE and project / ".claude" != conf:
                print(f"  NOTE   {project / '.claude' / name} sets outputStyle {style!r}, which wins in this workspace")

    plan.command("claude", "plugin", "marketplace", "add", str(KIT))
    plan.command("claude", "plugin", "marketplace", "update", "gcp-claude-kit")
    for plugin, scope in profile["plugins"].items():
        plan.command("claude", "plugin", "install", f"{plugin}@gcp-claude-kit", "--scope", scope)

    if args.with_rtk and extras.add_rtk(plan, conf) and card:
        extras.add_card_line(plan, project / card)
    if args.with_visual_explainer:
        extras.add_visual_explainer(plan, conf)
    if args.with_archify:
        extras.add_archify(plan, conf)
    plan.save()

    if apply:
        print(
            f"\nDone. Old files are in {plan.retired}. Start a new Claude Code session in {project};"
            f" the STATE block should appear. Undo: python3 {KIT / 'install.py'} --undo --project {project}"
        )
    else:
        print("\nNothing changed. Add --apply to do this.")


def register(tracker: str, name: str) -> str:
    """Root tracker text with a row for sub-project ``name`` in its ``## Projects`` table (added if missing)."""
    row = f"| [{name}]({name}/PROJECT.md) | <one line> | active |"
    lines = tracker.rstrip("\n").splitlines()
    if any(line.startswith(f"| [{name}](") for line in lines):
        return tracker
    if "## Projects" not in (line.strip() for line in lines):
        return tracker.rstrip("\n") + f"\n\n## Projects\n\n| Folder | What | Status |\n|---|---|---|\n{row}\n"
    at = next(i for i, line in enumerate(lines) if line.strip() == "## Projects") + 1
    while at < len(lines) and not lines[at].strip():
        at += 1
    if at < len(lines) and lines[at].startswith("|"):
        while at < len(lines) and lines[at].startswith("|"):
            at += 1
        lines.insert(at, row)
    else:
        lines[at:at] = ["| Folder | What | Status |", "|---|---|---|", row, ""]
    return "\n".join(lines) + "\n"


def add_project(name: str, project: Path, apply: bool) -> None:
    """Scaffold sub-project ``name`` (CLAUDE.md, PROJECT.md, TRACKER.md, kit.json) without overwriting anything, and
    list it in the workspace TRACKER.md."""
    if not re.fullmatch(r"[A-Za-z0-9][\w.-]*", name):
        print(f"sub-project must be a top-level folder name (letters, digits, _ . -), not {name!r}")
        return
    plan = Plan(project, apply)
    print(f"{'Adding' if apply else 'Plan for'} sub-project {name} in {project}")
    if not (project / ".claude" / "kit.json").is_file():
        print("  NOTE   no .claude/kit.json in the workspace yet: run the research or prod profile first")
    values = {"{name}": name, "{date}": time.strftime("%Y-%m-%d")}
    for template in sorted((TEMPLATES / "project").iterdir()):
        target = project / name / template.name
        if target.exists():
            print(f"  keep   {target}")
            continue
        text = template.read_text(encoding="utf-8")
        for key, value in values.items():
            text = text.replace(key, value)
        plan.put(None, target, text.encode("utf-8"))
    tracker = project / "TRACKER.md"
    before = (
        tracker.read_text(encoding="utf-8")
        if tracker.is_file()
        else (TEMPLATES / "workspace" / "TRACKER.md").read_text(encoding="utf-8")
    )
    plan.put(None, tracker, register(before, name).encode("utf-8"))
    plan.save()
    print(
        "\nDone. Fill in PROJECT.md (goal, claims) and the kit.json guard lists."
        if apply
        else "\nNothing changed. Add --apply to do this."
    )


def restore_key(step: dict) -> bool:
    """Put back the settings value a run replaced; False (with a note) when it was changed again since."""
    path = Path(step["dst"])
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except Exception as error:
        print(f"  skip   {path}: {error}; {step['key']} was {step['old']!r}")
        return False
    if settings.get(step["key"]) != step["new"]:
        print(f"  keep   {path}: {step['key']} was changed since the install")
        return False
    if step["had"]:
        settings[step["key"]] = step["old"]
    else:
        settings.pop(step["key"])
    path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    return True


def undo(project: Path) -> None:
    """Reverse the latest run: remove added files, move retired ones back, restore settings.json."""
    runs = sorted((project / ".claude" / "_retired").glob("*/manifest.json"))
    if not runs:
        print("no install to undo")
        return
    manifest = json.loads(runs[-1].read_text(encoding="utf-8"))
    left = []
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
        elif step["op"] == "key":
            if not restore_key(step):
                continue
        elif problem := extras.undo(step):
            left.append(problem)
            continue
        print(f"  undone {step['op']} {step.get('src') or step['dst']}")
    runs[-1].rename(runs[-1].with_name("manifest.undone.json"))
    print("Files restored. Plugins stay installed: remove them with `claude plugin uninstall <name>@gcp-claude-kit`.")
    for line in left:
        print(f"Still installed: {line}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", nargs="?", choices=[*sorted(PROFILES), "add-project"])
    parser.add_argument("name", nargs="?", help="add-project: the sub-project folder name")
    parser.add_argument("--project", required=True, help="workspace root: the folder that holds .claude/")
    parser.add_argument("--apply", action="store_true", help="make the changes (default: only show them)")
    parser.add_argument("--undo", action="store_true", help="reverse the latest --apply in this workspace")
    parser.add_argument("--no-global", action="store_true", help="skip the standing-rules CLAUDE.md (shared accounts)")
    parser.add_argument("--statusline", action="store_true", help="install the kit status line")
    parser.add_argument("--no-output-style", action="store_true", help="skip the answer-first output style")
    parser.add_argument("--with-rtk", action="store_true", help="add the rtk hook (shorter command output)")
    parser.add_argument("--with-visual-explainer", action="store_true", help="add visual-explainer (needs a browser)")
    parser.add_argument("--with-archify", action="store_true", help="add the archify diagram skill (needs Node)")
    args = parser.parse_args()
    global PROJECT
    project = PROJECT = Path(args.project).expanduser().resolve()
    if not project.is_dir():
        print(f"not a folder: {project}")
        return 2
    if args.undo:
        undo(project)
    elif args.command == "add-project":
        if not args.name:
            parser.error("add-project needs a folder name")
        add_project(args.name, project, args.apply)
    elif args.command:
        install(args, project)
    else:
        parser.error("give a profile (research, prod), add-project <folder>, or --undo")
    return 0


if __name__ == "__main__":
    sys.exit(main())
