"""End-to-end checks for the kit's hooks and scripts: feeds sample hook JSON in a throwaway git repo.

Run: python3 tests/test_hooks.py   (needs git and bash; no Claude Code needed)
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parents[1]
CORE = KIT / "plugins" / "gcp" / "scripts"
GATE = KIT / "plugins" / "gcp-research" / "scripts" / "gate.py"
PY = [str(CORE / "py.sh")]
results = []


def find_bash() -> str:
    """Bash to run the hooks with: on Windows the Git Bash that Claude Code uses, not the WSL one in System32."""
    git = shutil.which("git")
    if os.name == "nt" and git:
        for folder in Path(git).resolve().parents:
            if (folder / "bin" / "bash.exe").is_file():
                return str(folder / "bin" / "bash.exe")
    return "bash"


BASH = find_bash()


def hook(script: str, mode: str, event: dict, project: Path) -> subprocess.CompletedProcess:
    """Run a hook through the bash launcher exactly as hooks.json does."""
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(project)}
    return subprocess.run(
        [BASH, *PY, str(CORE / script), mode],
        input=json.dumps(event),
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok))
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"\n     {detail}"))


def asks(result: subprocess.CompletedProcess) -> bool:
    return '"permissionDecision": "ask"' in result.stdout


def sh(cwd: Path, *cmd: str) -> str:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, check=True).stdout


def make_repo(root: Path) -> None:
    sh(root, "git", "init", "-q", "-b", "main")
    sh(root, "git", "config", "user.email", "t@t")
    sh(root, "git", "config", "user.name", "t")


def bash_event(cmd: str, cwd: Path, **extra) -> dict:
    return {"tool_input": {"command": cmd}, "cwd": str(cwd), **extra}


def test_guard(tmp: Path) -> None:
    project = tmp / "geetesh"
    (project / ".claude").mkdir(parents=True)
    (project / "cvpr_2027" / "results").mkdir(parents=True)
    (project / "cvpr_2027" / "splits").mkdir()
    (project / "cvpr_2027" / "bench").mkdir()
    make_repo(project)
    root = {
        "guard": {
            "protected": ["models"],
            "ask": [{"pattern": "gpu_hold", "reason": "this command touches the standing GPU hold"}],
        }
    }
    paper = {"guard": {"frozen": ["cvpr_2027/splits"], "protected": ["results", "results_seeds"]}}
    (project / ".claude" / "kit.json").write_text(json.dumps(root))
    (project / "cvpr_2027" / "kit.json").write_text(json.dumps(paper))

    def pre_bash(cmd, cwd=project, **extra):
        return hook("guard.py", "pre-bash", bash_event(cmd, cwd, **extra), project)

    r = pre_bash("rm -rf cvpr_2027/results/old")
    check("rm -r in results asks and names the target", asks(r) and "cvpr_2027/results/old" in r.stdout, r.stdout)
    check("rm -r elsewhere passes", not pre_bash("rm -rf cvpr_2027/tmp").stdout.strip())
    check("cd then rm -r results_seeds asks", asks(pre_bash("cd cvpr_2027 && rm -r results_seeds/a")))
    check("plain rm of one file passes", not pre_bash("rm cvpr_2027/results/a.txt").stdout.strip())
    check("force-push asks", asks(pre_bash("git push --force origin exp/x")))
    check("reset --hard asks", asks(pre_bash("git reset --hard HEAD~1")))
    check("pkill asks", asks(pre_bash("pkill -f train.py")))
    check("tmux kill-window asks", asks(pre_bash("tmux kill-window -t btp_train:=a")))
    check("custom gpu_hold rule asks", asks(pre_bash("echo 30 > cvpr_2027/logs/gpu_hold_target_gib")))
    check("harmless command passes", not pre_bash("ls -la && git status").stdout.strip())
    check("heredoc body is ignored", not pre_bash("cat > notes.md <<'EOF'\nrm -rf results\nEOF").stdout.strip())

    def pre_write(path):
        return hook("guard.py", "pre-write", {"tool_input": {"file_path": str(path)}, "cwd": str(project)}, project)

    check("edit in frozen splits asks", asks(pre_write(project / "cvpr_2027" / "splits" / "fold0.json")))
    check("edit in bench passes", not pre_write(project / "cvpr_2027" / "bench" / "x.py").stdout.strip())

    bad = project / "cvpr_2027" / "bench" / "bad.py"
    bad.write_text("def f(:\n    return undefined_name\n")
    r = hook("guard.py", "post-py", {"tool_input": {"file_path": str(bad)}}, project)
    check("post-py reports a syntax error (exit 2)", r.returncode == 2 and "error" in r.stderr.lower(), r.stderr)
    good = project / "cvpr_2027" / "bench" / "good.py"
    good.write_text("def f():\n    return 1\n")
    r = hook("guard.py", "post-py", {"tool_input": {"file_path": str(good)}}, project)
    check("post-py passes clean code", r.returncode == 0 and not r.stderr.strip(), r.stderr)


def test_guard_prompts(tmp: Path) -> None:
    """Text that is never run does not prompt, hidden commands still do, and the question is readable."""
    project = tmp / "prompts"
    (project / ".claude").mkdir(parents=True)
    make_repo(project)
    (project / ".claude" / "kit.json").write_text(json.dumps({"guard": {"protected": ["results"]}}))

    def pre_bash(cmd):
        return hook("guard.py", "pre-bash", bash_event(cmd, project), project)

    quiet = {
        "searching for a risky word": "grep -rn 'pkill' src | head -5",
        "a commit message about it": "git commit -m 'ask before git push --force and pkill'",
        "a commit message in a heredoc": "git commit -m \"$(cat <<'EOF'\nnever run pkill\nEOF\n)\"",
        "a -f flag of a later command": "git push origin exp/a && cp -f a b",
        "a note with a risky word": "echo 'do not use git reset --hard'",
    }
    for name, cmd in quiet.items():
        r = pre_bash(cmd)
        check(f"no prompt for {name}", r.returncode == 0 and not r.stdout.strip(), r.stdout)
    risky = {
        "ssh": "ssh host 'pkill -f train.py'",
        "bash -c": "bash -c 'git reset --hard'",
        "echo piped to sh": "echo 'pkill -f x' | sh",
        "command substitution": 'echo "$(git push --force)"',
        "sudo": "sudo pkill -f x",
        "a comment line before it": "ls # list\npkill -f x",
        "an apostrophe in a comment": "ls # don't\npkill -f x",
        "git -C": "git -C sub push --force origin x",
        "rtk git push": "rtk git push --force",
        "rtk bypass rm": "rtk bypass rm -r results/x",
        "rtk with a flag": "rtk -v bypass rm -rf results/x",
        "rtk bypass pkill": "rtk bypass pkill -f x",
        "a comment before rm": "ls # list\nrm -r results/x",
    }
    for name, cmd in risky.items():
        r = pre_bash(cmd)
        check(f"still asks: {name}", asks(r), r.stdout + r.stderr)
    r = pre_bash("cd /tmp && echo start && git push --force origin exp/x && " + "echo padding; " * 40)
    reason = json.loads(r.stdout)["hookSpecificOutput"]["permissionDecisionReason"] if asks(r) else ""
    check(
        "the question says what, the risk and only the part that matters",
        reason.startswith("Claude wants to force-push")
        and "Risk: " in reason
        and "git push --force origin exp/x" in reason
        and "padding" not in reason,
        reason,
    )


def test_guard_powershell(tmp: Path) -> None:
    """The PowerShell tool gets the same questions, for its own delete and stop commands too."""
    project = tmp / "ps"
    (project / ".claude").mkdir(parents=True)
    make_repo(project)
    (project / ".claude" / "kit.json").write_text(json.dumps({"guard": {"protected": ["results"]}}))
    matchers = [
        block["matcher"]
        for event in ("PreToolUse", "PostToolUse")
        for block in json.loads((KIT / "plugins" / "gcp" / "hooks" / "hooks.json").read_text())["hooks"][event]
    ]
    check("hooks.json sends PowerShell to the guard", matchers.count("Bash|PowerShell") == 2, str(matchers))
    risky = (
        "git push --force origin main",
        "git.exe push --force origin main",
        "git status; if ($?) { git reset --hard }",
        "Remove-Item -Recurse -Force .\\results\\x",
        "remove-item results\\a, results\\b -rec",
        "Set-Location results; Remove-Item old -Recurse",
        "Get-ChildItem | ForEach-Object { Remove-Item -Recurse results\\x }",
        "Get-Process python | Stop-Process -Force",
        "Stop-Process -Name python",
        "taskkill /F /IM python.exe",
        "cmd /c 'taskkill /IM python.exe'",
    )
    quiet = (
        "Get-ChildItem results\\x | Select-Object -First 5",
        "Remove-Item -Force results\\a.txt",
        "Remove-Item -Recurse build",
        "Stop-Process -Id 1234",
        "taskkill /PID 1234",
        "Select-String -Pattern 'pkill' -Path a.txt",
        "Write-Output 'never git reset --hard'",
    )
    for commands, wanted in ((risky, True), (quiet, False)):
        for cmd in commands:
            r = hook("guard.py", "pre-bash", bash_event(cmd, project, tool_name="PowerShell"), project)
            check(f"PowerShell {'asks' if wanted else 'passes'}: {cmd}", asks(r) is wanted, r.stdout + r.stderr)


def test_guard_with_rtk(tmp: Path) -> None:
    """With the real rtk hook active, the guard still asks; skipped when rtk is not installed."""
    rtk = shutil.which("rtk")
    if not rtk or subprocess.run([rtk, "gain"], capture_output=True, stdin=subprocess.DEVNULL).returncode != 0:
        print("SKIP guard with the rtk hook active (rtk is not installed)")
        return
    project = tmp / "rtk"
    (project / ".claude").mkdir(parents=True)
    make_repo(project)
    (project / ".claude" / "kit.json").write_text(json.dumps({"guard": {"protected": ["results"]}}))
    env = {**os.environ, "CLAUDE_CONFIG_DIR": str(tmp / "rtk-conf")}
    for cmd in ("git push --force", "rm -r results/x", "pkill"):
        event = {**bash_event(cmd, project), "tool_name": "Bash", "hook_event_name": "PreToolUse"}
        r = subprocess.run([rtk, "hook", "claude"], input=json.dumps(event), capture_output=True, text=True, env=env)
        out = json.loads(r.stdout)["hookSpecificOutput"] if r.stdout.strip() else {}
        # an "ask" wins over "allow", but rtk should not be voting at all
        check(f"rtk does not approve: {cmd}", out.get("permissionDecision") in (None, "ask"), r.stdout)
        check(f"guard asks next to rtk: {cmd}", asks(hook("guard.py", "pre-bash", event, project)))
        rewritten = out.get("updatedInput", {}).get("command", f"rtk bypass {cmd}")
        r = hook("guard.py", "pre-bash", bash_event(rewritten, project), project)
        check(f"guard asks for the rewritten form: {rewritten}", asks(r), r.stdout)


def test_guard_branches_layout(tmp: Path) -> None:
    project = tmp / "team"
    (project / ".claude").mkdir(parents=True)
    make_repo(project)
    (project / "README.md").write_text("x")
    sh(project, "git", "add", "README.md")
    sh(project, "git", "commit", "-qm", "init")
    config = {
        "guard": {
            "protected_branches": ["main"],
            "write_blocked_branches": ["main"],
            "layout": [{"dir": ".", "allowed": [".git", ".claude", "README.md", "src"]}],
            "ask": [
                {"pattern": r"\bgh\s+pr\s+merge\b", "reason": "only pr-merger merges", "exempt_agents": ["pr-merger"]}
            ],
        }
    }
    (project / ".claude" / "kit.json").write_text(json.dumps(config))

    def pre_bash(cmd, **extra):
        return hook("guard.py", "pre-bash", bash_event(cmd, project, **extra), project)

    check("commit on protected main asks", asks(pre_bash("git commit -m x")))
    check("push to main asks", asks(pre_bash("git push origin HEAD:main")))
    check("gh pr merge asks for the main agent", asks(pre_bash("gh pr merge 3 --squash")))
    check(
        "gh pr merge passes for pr-merger",
        not pre_bash("gh pr merge 3 --squash", agent_type="pr-merger").stdout.strip(),
    )
    check("mkdir outside layout asks", asks(pre_bash("mkdir scratch")))
    check("mkdir allowed entry passes", not pre_bash("mkdir src").stdout.strip())
    r = hook("guard.py", "pre-write", {"tool_input": {"file_path": str(project / "notes.txt")}}, project)
    check("new top-level file asks", asks(r))
    sh(project, "git", "checkout", "-qb", "exp/a")
    check("commit on a feature branch passes", not pre_bash("git commit -m x").stdout.strip())
    (project / "stray").mkdir()
    r = hook("guard.py", "post-bash", bash_event("true", project), project)
    check("post-bash reports stray entries", "stray" in r.stdout, r.stdout)
    config["guard"]["enabled"] = False
    (project / ".claude" / "kit.json").write_text(json.dumps(config))
    check("guard.enabled false turns guards off", not pre_bash("git push --force").stdout.strip())
    (project / ".claude" / "kit.json").write_text("{ broken json")
    check("broken kit.json falls back to defaults", asks(pre_bash("git push --force")))
    r = hook("context.py", "session", {"cwd": str(project)}, project)
    check("broken kit.json is reported at session start", "could not be read" in r.stdout, r.stdout)


def test_context(tmp: Path) -> None:
    project = tmp / "ctx"
    sub = project / "sub"
    (project / ".claude").mkdir(parents=True)
    sub.mkdir()
    make_repo(project)
    (project / "CLAUDE.md").write_text(
        "# root\n## 3. Style\nx\n## 4. Ask\nask rule\n## 5. Verify\nverify rule\n## 6. Code\nno\n"
    )
    (project / ".claude" / "card.md").write_text("RULES CARD LINE")
    config = {
        "rules_card": ".claude/card.md",
        "prompt_commands": ["echo hold-ok"],
        "state": [{"label": "answer", "cmd": "echo 42"}],
    }
    (project / ".claude" / "kit.json").write_text(json.dumps(config))

    r = hook("context.py", "session", {"cwd": str(project)}, project)
    check("session state lists configured commands", "answer: 42" in r.stdout, r.stdout)
    r = hook("context.py", "prompt", {"cwd": str(project)}, project)
    out = json.loads(r.stdout)["hookSpecificOutput"]
    check(
        "prompt adds the rules card and prompt commands",
        out["hookEventName"] == "UserPromptSubmit"
        and "RULES CARD LINE" in out["additionalContext"]
        and "hold-ok" in out["additionalContext"],
        r.stdout,
    )
    r = hook("context.py", "compact", {"cwd": str(sub)}, project)
    check(
        "compact re-injects the nearest CLAUDE.md in full",
        "## 6. Code" in r.stdout and "ask rule" in r.stdout,
        r.stdout,
    )
    config["compact_reinject"] = [{"file": "CLAUDE.md", "from": "## 4. ", "to": "## 6. "}]
    (project / ".claude" / "kit.json").write_text(json.dumps(config))
    r = hook("context.py", "compact", {"cwd": str(project)}, project)
    check(
        "compact section cut keeps 4-5 only",
        "verify rule" in r.stdout and "## 6. Code" not in r.stdout and "## 3. Style" not in r.stdout,
        r.stdout,
    )
    (project / ".claude" / "STATE.md").write_text(
        "# STATE\n## Verified facts (do not redo)\n- tests pass at commit abc123\n"
    )
    r = hook("context.py", "compact", {"cwd": str(project)}, project)
    check("compact re-injects the handoff note", "tests pass at commit abc123" in r.stdout, r.stdout)
    r = hook("context.py", "session", {"cwd": str(project)}, project)
    check("session start (incl. after /clear) shows the handoff note", "abc123" in r.stdout, r.stdout)
    bare = tmp / "bare"
    bare.mkdir()
    r = hook("context.py", "session", {"cwd": str(bare)}, bare)
    check("no kit.json and no git: session says nothing", not r.stdout.strip(), r.stdout)


def test_subprojects(tmp: Path) -> None:
    project = tmp / "multi"
    for folder in ("paper_a", "paper_b", "plain"):
        (project / folder).mkdir(parents=True)
    (project / ".claude").mkdir()
    make_repo(project)
    (project / "CLAUDE.md").write_text("ROOT RULES\n")
    (project / "paper_a" / "CLAUDE.md").write_text("PAPER A RULES\n")
    (project / "paper_b" / "CLAUDE.md").write_text("PAPER B RULES\n")
    (project / "paper_a" / "card.md").write_text("PAPER A CARD")
    (project / ".claude" / "card.md").write_text("ROOT CARD")
    (project / "paper_a" / "TRACKER.md").write_text("## Open items\n- [ ] one\n- [ ] two\n- [x] done\n")
    root = {"rules_card": ".claude/card.md", "state": [{"label": "root", "cmd": "echo r"}]}
    a = {
        "rules_card": "paper_a/card.md",
        "guard": {"frozen": ["paper_a/splits"]},
        "state": [{"label": "a", "cmd": "echo aa"}],
    }
    b = {"active": False, "guard": {"protected": ["results"]}}
    (project / ".claude" / "kit.json").write_text(json.dumps(root))
    (project / "paper_a" / "kit.json").write_text(json.dumps(a))
    (project / "paper_b" / "kit.json").write_text(json.dumps(b))

    r = hook("context.py", "session", {"cwd": str(project)}, project)
    check(
        "session lists sub-projects with open items and their state",
        "paper_a: 2 open items" in r.stdout
        and "paper_b (inactive)" in r.stdout
        and "a: aa" in r.stdout
        and "plain" not in r.stdout,
        r.stdout,
    )
    r = hook("context.py", "prompt", {"cwd": str(project / "paper_a")}, project)
    check(
        "prompt inside a sub-project adds its card to the root card",
        "ROOT CARD" in r.stdout and "PAPER A CARD" in r.stdout,
        r.stdout,
    )
    r = hook("context.py", "prompt", {"cwd": str(project)}, project)
    check(
        "prompt at the root has only the root card",
        "ROOT CARD" in r.stdout and "PAPER A CARD" not in r.stdout,
        r.stdout,
    )
    r = hook("context.py", "compact", {"cwd": str(project)}, project)
    check(
        "compact restates root + active sub-projects only",
        "ROOT RULES" in r.stdout and "PAPER A RULES" in r.stdout and "PAPER B RULES" not in r.stdout,
        r.stdout,
    )
    r = hook("context.py", "compact", {"cwd": str(project / "paper_a")}, project)
    check(
        "compact from inside a sub-project restates root once and its own once",
        r.stdout.count("PAPER A RULES") == 1 and r.stdout.count("ROOT RULES") == 1,
        r.stdout,
    )

    def pre_write(path):
        return hook("guard.py", "pre-write", {"tool_input": {"file_path": str(path)}, "cwd": str(project)}, project)

    check("sub-project frozen folder asks", asks(pre_write(project / "paper_a" / "splits" / "f.json")))
    check("other folders pass", not pre_write(project / "paper_a" / "bench.py").stdout.strip())
    r = hook("guard.py", "pre-bash", bash_event("rm -rf paper_b/results/x", project), project)
    check("sub-project protected folder asks from the root (inactive too)", asks(r), r.stdout)
    r = hook("guard.py", "pre-bash", bash_event("rm -rf results/x", project / "paper_a"), project)
    check("protected names apply in every sub-project", asks(r), r.stdout)
    (project / "paper_b" / "kit.json").write_text(json.dumps({"guard": ["not", "an", "object"]}))
    r = hook("guard.py", "pre-write", {"tool_input": {"file_path": str(project / "paper_a" / "splits" / "f")}}, project)
    check("a malformed sub-project guard does not switch the other guards off", asks(r), r.stdout)
    r = hook("context.py", "session", {"cwd": str(project)}, project)
    check("a malformed sub-project guard is reported", "guard is not an object" in r.stdout, r.stdout)
    (project / "paper_b" / "kit.json").write_text("{ broken")
    r = hook("context.py", "session", {"cwd": str(project)}, project)
    check("broken sub-project kit.json is reported", "paper_b/kit.json could not be read" in r.stdout, r.stdout)


def test_installer(tmp: Path) -> None:
    project = tmp / "ws"
    (project / ".claude" / "agents").mkdir(parents=True)
    (project / ".claude" / "skills" / "log").mkdir(parents=True)
    (project / ".claude" / "hooks").mkdir()
    (project / ".claude" / "agents" / "regression-guard.md").write_text("old")
    (project / ".claude" / "agents" / "my-own.md").write_text("mine")
    (project / ".claude" / "skills" / "log" / "SKILL.md").write_text("old")
    (project / ".claude" / "hooks" / "guard.py").write_text("old")
    (project / ".claude" / "hooks" / "keep.sh").write_text("unrelated")
    hooks = {
        "PreToolUse": [
            {
                "matcher": "Bash",
                "hooks": [{"type": "command", "command": '"$CLAUDE_PROJECT_DIR"/.claude/hooks/guard.py pre-bash'}],
            }
        ]
    }
    (project / ".claude" / "settings.json").write_text(json.dumps({"model": "opus", "hooks": hooks}))
    env = {**os.environ, "CLAUDE_CONFIG_DIR": str(tmp / "conf"), "PATH": "/usr/bin:/bin"}

    def install(*args, conf=None):
        if conf:
            env["CLAUDE_CONFIG_DIR"] = str(conf)
        return subprocess.run(
            [sys.executable, str(KIT / "install.py"), *args, "--project", str(project)],
            capture_output=True,
            text=True,
            env=env,
        )

    r = install("research")
    check(
        "plan changes nothing",
        r.returncode == 0
        and (project / ".claude" / "agents" / "regression-guard.md").exists()
        and "plan  retire" in r.stdout,
        r.stdout + r.stderr,
    )
    r = install("research", "--apply")
    settings = json.loads((project / ".claude" / "settings.json").read_text())
    kit = json.loads((project / ".claude" / "kit.json").read_text())
    check(
        "apply retires clashing agents/skills and hook scripts, keeps the rest",
        not (project / ".claude" / "agents" / "regression-guard.md").exists()
        and not (project / ".claude" / "skills" / "log").exists()
        and not (project / ".claude" / "hooks" / "guard.py").exists()
        and (project / ".claude" / "agents" / "my-own.md").exists()
        and (project / ".claude" / "hooks" / "keep.sh").exists(),
        r.stdout + r.stderr,
    )
    check(
        "apply drops old hooks, keeps other settings",
        "hooks" not in settings and settings.get("model") == "opus",
        str(settings),
    )
    check(
        "apply writes kit.json from the template with kit_repo",
        kit.get("kit_repo") == str(KIT) and "python" in kit,
        str(kit),
    )
    check(
        "apply adds rules card and global CLAUDE.md",
        (project / ".claude" / "rules-card.md").is_file() and (tmp / "conf" / "CLAUDE.md").is_file(),
    )
    # the lab-server case: the login (and so statusline.py) lives in the workspace's own .claude
    for _ in range(2):
        install("research", "--apply", "--statusline", conf=project / ".claude")
    command = json.loads((project / ".claude" / "settings.json").read_text())["statusLine"]["command"]
    install("prod", conf=tmp / "conf")
    check(
        "re-running with --statusline keeps the status line script",
        (project / ".claude" / "statusline.py").is_file() and "statusline.py" in command,
        command,
    )
    (project / ".claude" / "kit.json").write_text(json.dumps({"kit_repo": str(KIT), "mine": 1}))
    r = install("prod")
    check("existing kit.json is kept", "keep" in r.stdout and "kit.json" in r.stdout, r.stdout)
    r = install("add-project", "paper_x", "--apply")
    files = [project / "paper_x" / n for n in ("CLAUDE.md", "PROJECT.md", "TRACKER.md", "kit.json")]
    sub = json.loads(files[3].read_text()) if files[3].is_file() else {}
    tracker = (project / "TRACKER.md").read_text() if (project / "TRACKER.md").is_file() else ""
    check(
        "add-project scaffolds the four files with the name filled in",
        all(f.is_file() for f in files) and sub.get("tracker", {}).get("path") == "paper_x/TRACKER.md",
        r.stdout + r.stderr,
    )
    check("add-project lists it in the workspace tracker", "| [paper_x](paper_x/PROJECT.md)" in tracker, tracker)
    files[0].write_text("edited")
    r = install("add-project", "paper_y", "--apply")
    tracker = (project / "TRACKER.md").read_text()
    check(
        "second project goes into the same table",
        tracker.count("| [paper_") == 2 and tracker.index("paper_y") < tracker.index("## Open items"),
        tracker,
    )
    r = install("add-project", "paper_x", "--apply")
    check("add-project never overwrites", files[0].read_text() == "edited" and "keep" in r.stdout, r.stdout)
    for _ in range(4):
        install("--undo")
    r = install("--undo")
    check(
        "undo restores the original setup",
        (project / ".claude" / "agents" / "regression-guard.md").is_file()
        and "hooks" in json.loads((project / ".claude" / "settings.json").read_text())
        and not (project / "paper_x").joinpath("PROJECT.md").exists(),
        r.stdout + r.stderr,
    )


FAKE_TOOL = """
import json, os, shutil, sys
from pathlib import Path
name, args, conf = sys.argv[1], sys.argv[2:], Path(os.environ["CLAUDE_CONFIG_DIR"])
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(" ".join([name, *args]) + "\\n")
if name == "rtk":
    if args == ["gain"]:
        sys.exit(int(os.environ.get("FAKE_RTK_WRONG", "0")))
    if args == ["--version"]:
        print("rtk 9.9.9")
    if args[0] == "init":
        conf = Path(os.environ["FAKE_RTK_HOME"]) if os.environ.get("FAKE_RTK_HOME") else conf
        conf.mkdir(parents=True, exist_ok=True)
        path = conf / "settings.json"
        data = json.loads(path.read_text()) if path.exists() else {}
        block = {"matcher": "Bash", "hooks": [{"type": "command", "command": "rtk hook claude"}]}
        data.setdefault("hooks", {}).setdefault("PreToolUse", []).append(block)
        path.write_text(json.dumps(data))
elif name == "node":
    print(os.environ.get("FAKE_NODE", "v24.0.0"))
elif name == "npx":
    skill = conf / "skills" / "archify"
    if "remove" in args:
        shutil.rmtree(skill)
    else:
        skill.mkdir(parents=True)
        (skill / "package.json").write_text('{"version": "3.0.0"}')
elif name == "claude" and "list" in args:
    print('[{"id": "visual-explainer@visual-explainer-marketplace", "version": "0.1.0"}]')
"""


def test_extras(tmp: Path) -> None:
    """Output style and third-party extras, with stand-ins for rtk, npx, node and claude."""
    project, conf, home, tools = tmp / "xws", tmp / "xconf", tmp / "xhome", tmp / "tools"
    for folder in (project / ".claude", conf, home, tools):
        folder.mkdir(parents=True)
    (tools / "fake.py").write_text(FAKE_TOOL)
    for name in ("rtk", "npx", "node", "claude"):
        if os.name == "nt":
            (tools / f"{name}.cmd").write_text(f'@"{sys.executable}" "{tools / "fake.py"}" {name} %*\n')
        else:
            (tools / name).write_text(f'#!/bin/sh\nexec "{sys.executable}" "{tools / "fake.py"}" {name} "$@"\n')
            (tools / name).chmod(0o755)
    log = tmp / "calls.log"
    env = {
        **os.environ,
        "CLAUDE_CONFIG_DIR": str(conf),
        "HOME": str(home),
        "USERPROFILE": str(home),
        "DISPLAY": ":0",
        "FAKE_LOG": str(log),
        "PATH": str(tools) + os.pathsep + os.environ["PATH"],
    }
    every = ("--with-rtk", "--with-visual-explainer", "--with-archify")

    def install(*args, **extra):
        return subprocess.run(
            [sys.executable, str(KIT / "install.py"), *args, "--project", str(project)],
            capture_output=True,
            text=True,
            env={**env, **extra},
        )

    def settings(folder=conf):
        path = folder / "settings.json"
        return json.loads(path.read_text()) if path.exists() else {}

    def calls():
        return log.read_text() if log.exists() else ""

    before = {"model": "opus", "outputStyle": "Concise"}
    (conf / "settings.json").write_text(json.dumps(before))
    r = install("research", *every)
    check(
        "dry run lists every extra and changes nothing",
        all(
            t in r.stdout
            for t in ("Concise -> answer-first", "rtk init", "nicobailon/visual-explainer", "npx -y skills")
        )
        and settings() == before
        and not (conf / "skills").exists()
        and "init" not in calls(),
        r.stdout + r.stderr,
    )
    card = project / ".claude" / "rules-card.md"
    card.write_text("MY RULES\n")
    r = install("research", "--apply", *every)
    check(
        "apply sets the output style and keeps other settings",
        settings().get("outputStyle") == "answer-first"
        and settings().get("model") == "opus"
        and (conf / "output-styles" / "answer-first.md").is_file(),
        r.stdout + r.stderr,
    )
    check("apply puts the rtk hook in the config folder", "rtk hook claude" in json.dumps(settings()), r.stdout)
    check("rtk is called with --hook-only", "rtk init -g --hook-only" in calls(), calls())
    check("archify lands in the config folder", (conf / "skills" / "archify").is_dir(), r.stdout)
    check(
        "an existing rules card gets the rtk line", card.read_text().startswith("MY RULES\n- If rtk"), card.read_text()
    )
    check("versions are printed", all(v in r.stdout for v in ("9.9.9", "0.1.0", "3.0.0")), r.stdout)
    changed = {**settings(), "theme": "dark"}
    (conf / "settings.json").write_text(json.dumps(changed))
    r = install("--undo")
    check(
        "undo restores the old style, drops the rtk hook, keeps later settings",
        settings() == {**before, "theme": "dark"},
        str(settings()) + r.stdout + r.stderr,
    )
    check(
        "undo removes archify, the style file and the card line",
        not (conf / "skills" / "archify").exists()
        and not (conf / "output-styles" / "answer-first.md").exists()
        and card.read_text() == "MY RULES\n",
        r.stdout + r.stderr,
    )
    check(
        "undo names the plugin that stays and how to remove it", "claude plugin uninstall visual-" in r.stdout, r.stdout
    )

    (conf / "settings.json").write_text(json.dumps(before))
    log.unlink()
    r = install("research", "--apply", "--no-output-style")
    check(
        "without flags no extra is touched, --no-output-style keeps the style",
        settings() == before and not any(t in calls() for t in ("rtk", "npx", "visual")),
        calls() + r.stderr,
    )
    r = install("research", "--apply", "--no-global")
    check("--no-global still sets the output style", settings().get("outputStyle") == "answer-first", r.stdout)
    (conf / "settings.json").write_text(json.dumps({"outputStyle": "Mine"}))
    r = install("--undo")
    check("undo keeps a style chosen after the install", settings() == {"outputStyle": "Mine"}, r.stdout)
    r = install("research", "--apply", "--with-rtk", FAKE_RTK_WRONG="1")
    check(
        "a wrong rtk prints the official install command and stops that step",
        "rtk-ai/rtk/master/install.sh" in r.stdout and "Rust Type Kit" in r.stdout and "hooks" not in settings(),
        r.stdout + r.stderr,
    )
    r = install("research", "--apply", "--with-rtk", FAKE_RTK_HOME=str(home / ".claude"))
    check(
        "a hook written to ~/.claude is moved to the config folder",
        "rtk hook claude" in json.dumps(settings()) and "hooks" not in settings(home / ".claude"),
        r.stdout + r.stderr,
    )
    r = install("research", "--apply", "--with-archify", FAKE_NODE="v18.0.0")
    check(
        "archify is skipped on an old Node",
        "needs Node" in r.stdout and not (conf / "skills" / "archify").exists(),
        r.stdout,
    )

    # the lab-server case: the workspace's own .claude is the account config, so both share one settings.json
    own = project / ".claude"
    lab = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo old"}]}]}}
    (own / "settings.json").write_text(json.dumps(lab))
    install("research", "--apply", "--with-rtk", CLAUDE_CONFIG_DIR=str(own))
    install("research", "--apply", CLAUDE_CONFIG_DIR=str(own))
    text = json.dumps(settings(own))
    check(
        "a later install keeps the rtk hook and drops the old one", "rtk hook" in text and "echo old" not in text, text
    )


def test_gate(tmp: Path) -> None:
    remote, repo = tmp / "remote.git", tmp / "repo"
    sh(tmp, "git", "init", "-q", "--bare", "-b", "main", str(remote))
    repo.mkdir()
    make_repo(repo)
    (repo / "README.md").write_text("x")
    sh(repo, "git", "add", ".")
    sh(repo, "git", "commit", "-qm", "init")
    sh(repo, "git", "remote", "add", "origin", str(remote))
    sh(repo, "git", "push", "-q", "origin", "main")
    sh(repo, "git", "checkout", "-qb", "exp/foo")
    (repo / "train.py").write_text("print('ok')\n")
    sh(repo, "git", "add", "train.py")
    sh(repo, "git", "commit", "-qm", "train")
    env = {**os.environ, "HOME": str(tmp / "home")}

    def gate(*args):
        return subprocess.run([sys.executable, str(GATE), *args], capture_output=True, text=True, env=env)

    r = gate("check", str(repo))
    check("gate check passes clean work", r.returncode == 0, r.stdout)
    r = gate("approve", str(repo))
    check("gate approve needs a summary", r.returncode == 2, r.stdout)
    r = gate("approve", str(repo), "--summary", "reviewed train.py")
    check("gate approve stamps the commit", r.returncode == 0 and "APPROVED" in r.stdout, r.stdout)
    check("gate status: approved", gate("status", str(repo)).returncode == 0)
    (repo / "train.py").write_text("print('changed')\n")
    check("gate status: edit after approval is not approved", gate("status", str(repo)).returncode == 1)
    (repo / "key.py").write_text("TOKEN = 'hf_" + "a" * 34 + "'\n")
    (repo / "big.bin").write_bytes(b"0" * 10)
    sh(repo, "git", "add", ".")
    sh(repo, "git", "commit", "-qm", "bad")
    r = gate("check", str(repo))
    check(
        "gate check fails on a secret and a weights file",
        r.returncode == 1 and "possible secret" in r.stdout and "big.bin" in r.stdout,
        r.stdout,
    )


def test_misc(tmp: Path) -> None:
    statusline = KIT / "global" / "statusline.py"
    project = tmp / "geetesh"
    r = subprocess.run(
        [sys.executable, str(statusline)],
        capture_output=True,
        text=True,
        input=json.dumps(
            {"model": {"display_name": "Opus"}, "context_window": {"total_input_tokens": 52000}, "cwd": str(project)}
        ),
    )
    check("statusline prints model, context and branch", r.stdout.startswith("Opus | ctx 52k | main"), r.stdout)

    sample = tmp / "w.py"
    sample.write_text("# " + "x" * 100 + "\nx = 1\n")
    r = subprocess.run(
        [sys.executable, str(CORE / "check_comment_width.py"), str(sample)], capture_output=True, text=True
    )
    check("width checker flags a long comment", r.returncode == 1 and ":1:" in r.stdout, r.stdout)

    repo = tmp / "pc"
    repo.mkdir()
    make_repo(repo)
    hooks = repo / ".githooks"
    hooks.mkdir()
    shutil.copy(KIT / "plugins" / "gcp-prod" / "templates" / "pre-commit", hooks / "pre-commit")
    (hooks / "pre-commit").chmod(0o755)
    sh(repo, "git", "config", "core.hooksPath", ".githooks")
    (repo / "a.py").write_text("path = '/home/soumen_btp/data'\n")
    sh(repo, "git", "add", "a.py")
    r = subprocess.run(["git", "commit", "-qm", "x"], cwd=repo, capture_output=True, text=True)
    check("pre-commit blocks an absolute home path", r.returncode != 0 and "home path" in r.stderr, r.stderr)
    (repo / "a.py").write_text("path = 'data'\n")
    sh(repo, "git", "add", "a.py")
    r = subprocess.run(["git", "commit", "-qm", "x"], cwd=repo, capture_output=True, text=True)
    check("pre-commit lets clean code through", r.returncode == 0, r.stderr)

    for path in KIT.rglob("*.json"):
        try:
            json.loads(path.read_text())
            ok = True
        except Exception as error:
            ok, detail = False, str(error)
        check(f"valid JSON: {path.relative_to(KIT)}", ok, "" if ok else detail)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        for test in (
            test_guard,
            test_guard_prompts,
            test_guard_powershell,
            test_guard_with_rtk,
            test_guard_branches_layout,
            test_context,
            test_subprojects,
            test_installer,
            test_extras,
            test_gate,
            test_misc,
        ):
            test(tmp)
    failed = [name for name, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    sys.exit(1 if failed else 0)
