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


def hook(script: str, mode: str, event: dict, project: Path) -> subprocess.CompletedProcess:
    """Run a hook through the bash launcher exactly as hooks.json does."""
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(project)}
    return subprocess.run(
        ["bash", *PY, str(CORE / script), mode],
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
            test_guard_branches_layout,
            test_context,
            test_subprojects,
            test_installer,
            test_gate,
            test_misc,
        ):
            test(tmp)
    failed = [name for name, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    sys.exit(1 if failed else 0)
