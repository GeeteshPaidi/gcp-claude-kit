"""Review gate for code that is about to run on a GPU (or anywhere expensive). Changes nothing in the repo.

  gate.py check <path>                      mechanical clean / merge-ready checks
  gate.py approve <path> --summary "..." [--must-have used|"n/a: why"]
                                            re-run the checks, then record approval of HEAD
  gate.py status <path>                     is HEAD approved? (exit 0 yes, 1 no)

<path> is any folder inside the git checkout. An approval covers one commit with a clean tree; any later change
needs a new one. Settings: ``gate`` block of <root>/.claude/kit.json, overridden by the sub-project's kit.json.
Deliberately not a hook: a gate that prompts stalls unattended runs.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

STAMPS = Path.home() / ".claude" / "gate_stamps"
BAD_EXT = (
    ".wav",
    ".flac",
    ".mp3",
    ".safetensors",
    ".pt",
    ".pth",
    ".ckpt",
    ".bin",
    ".npy",
    ".npz",
    ".parquet",
    ".arrow",
    ".tar",
    ".zst",
    ".zip",
    ".pyc",
    ".log",
    ".h5",
    ".onnx",
)
SECRET = (
    r"hf_[A-Za-z0-9]{30,}|\bsk-[A-Za-z0-9_-]{24,}|AIza[0-9A-Za-z_-]{30,}|gh[pousr]_[A-Za-z0-9]{30,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY"
)


def git(folder: Path, *args: str, timeout: int = 60) -> tuple[int, str]:
    """Return code and stdout of a git command run in ``folder``."""
    result = subprocess.run(
        ["git", "-C", str(folder), *args], capture_output=True, text=True, errors="replace", timeout=timeout
    )
    return result.returncode, result.stdout


def _gate_block(path: Path) -> dict:
    """The ``gate`` block of one kit.json, or {} when it is missing or unreadable."""
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("gate", {}) if path.is_file() else {}
    except Exception:
        return {}


def config_for(top: Path, folder: Path) -> dict:
    """The ``gate`` block of the root kit.json (searched from the checkout upwards), with the ``gate`` block of the
    sub-project ``folder`` lies in (``<root>/<sub>/kit.json``) laid over it key by key.

    Parameters:
    -----------
    top : Path
        root of the git checkout
    folder : Path
        the folder whose code is about to run
    """
    for root in [top, *top.parents]:
        if (root / ".claude" / "kit.json").is_file():
            cfg = _gate_block(root / ".claude" / "kit.json")
            try:
                sub = Path(os.path.abspath(folder)).relative_to(root).parts[:1]
            except ValueError:
                sub = ()
            return {**cfg, **(_gate_block(root / sub[0] / "kit.json") if sub else {})}
    return {}


def dirty(top: Path) -> list[str]:
    """Uncommitted or untracked paths, ignoring a ``.venv`` symlink to a shared env."""
    lines = git(top, "status", "--porcelain")[1].splitlines()
    return [line for line in lines if not (line == "?? .venv" and (top / ".venv").is_symlink())]


def base_ref(top: Path, cfg: dict) -> str | None:
    """Ref the work is compared with: ``gate.base``, else origin/main, else the upstream branch."""
    for ref in [cfg.get("base"), "origin/main", "origin/master", "@{u}"]:
        if ref and git(top, "rev-parse", "--verify", "-q", ref)[0] == 0:
            return ref
    return None


def checks(top: Path, cfg: dict) -> tuple[list[str], list[str]]:
    """(failures, warnings) for the committed state of the checkout.

    Parameters:
    -----------
    top : Path
        root of the git checkout
    cfg : dict
        ``gate`` block of kit.json
    """
    fail, warn = [], []
    branch = git(top, "rev-parse", "--abbrev-ref", "HEAD")[1].strip()
    if paths := dirty(top):
        fail.append(f"{len(paths)} uncommitted/untracked path(s), e.g. " + "; ".join(p.strip() for p in paths[:8]))
    base = base_ref(top, cfg)
    if not base:
        warn.append("no base ref (origin/main or upstream): only the working tree was checked")
        return fail, warn
    merge_base = git(top, "merge-base", base, "HEAD")[1].strip()
    code, out = git(top, "merge-tree", "--write-tree", "--name-only", base, "HEAD")
    if code == 1:
        fail.append(f"does not merge cleanly into {base}: " + " ".join(out.splitlines()[1:8]))
    elif code > 1:
        warn.append("git too old for merge-tree --write-tree; merge check skipped")
    behind = git(top, "rev-list", "--count", f"HEAD..{base}")[1].strip()
    if behind not in ("", "0"):
        warn.append(f"{behind} commit(s) behind {base}")

    changed = []
    for line in git(top, "diff", "--name-status", "--no-renames", merge_base, "HEAD")[1].splitlines():
        status, path = line.split("\t", 1)
        changed.append((status, path))

    exp = branch.split("/", 1)[-1]
    own = cfg.get("own_folder")  # e.g. "experiments/{exp}/": exp branches must stay inside their folder
    if own and branch.startswith(tuple(cfg.get("own_folder_branches", ["exp/"]))):
        mine = own.format(exp=exp)
        shared_ok = re.compile(cfg.get("shared_ok", r"^$"))
        foreign = [p for _, p in changed if not p.startswith(mine) and not shared_ok.match(p)]
        if foreign:
            fail.append(f"{len(foreign)} change(s) outside {mine}: " + ", ".join(foreign[:6]))
    for required in cfg.get("required_files", []):
        if (
            branch.startswith(tuple(cfg.get("own_folder_branches", ["exp/"])))
            and not (top / required.format(exp=exp)).is_file()
        ):
            fail.append(f"{required.format(exp=exp)} is missing")

    max_bytes = float(cfg.get("max_mb", 5)) * 1_000_000
    allow_big = set(cfg.get("allow_big", ["uv.lock", "poetry.lock", "package-lock.json"]))
    for status, path in changed:
        file = top / path
        if status == "D" or not file.is_file():
            continue
        if path.endswith(BAD_EXT) or "/outputs/" in path or Path(path).name == ".env":
            fail.append(f"{path}: data/weights/output/secret file is committed")
        if file.stat().st_size > max_bytes and path not in allow_big:
            fail.append(f"{path}: larger than {cfg.get('max_mb', 5)} MB")
            continue
        if path.endswith(".py"):
            try:
                compile(file.read_bytes(), path, "exec")
            except (SyntaxError, ValueError) as error:
                fail.append(f"{path}: Python syntax error ({error})")
        if (
            path.endswith((".sh", ".sbatch"))
            and subprocess.run(["bash", "-n", str(file)], capture_output=True).returncode
        ):
            fail.append(f"{path}: shell syntax error")

    # secrets and conflict markers count everywhere; project patterns (paths) are skipped on comment lines
    always = [(re.compile(SECRET), "possible secret"), (re.compile(r"^(<{7}|>{7}) "), "merge conflict marker")]
    custom = [(re.compile(p["pattern"]), p.get("reason", p["pattern"])) for p in cfg.get("forbid_patterns", [])]
    current, line_no, hits = None, 0, {}
    for line in git(top, "diff", "--no-renames", "-U0", merge_base, "HEAD")[1].splitlines():
        if line.startswith("+++ "):
            current = line[6:]
        elif line.startswith("@@"):
            match = re.search(r"\+(\d+)", line)
            line_no = int(match[1]) if match else 0
        elif line.startswith("+") and current:
            text, where = line[1:], f"{current}:{line_no}"
            line_no += 1
            comment = text.lstrip().startswith("#")
            for pattern, reason in always + ([] if comment else custom):
                if pattern.search(text):
                    hits.setdefault(reason, []).append(where)
    fail += [f"{k}: " + ", ".join(v[:6]) + (f" (+{len(v) - 6} more)" if len(v) > 6 else "") for k, v in hits.items()]
    return fail, warn


def head(top: Path) -> str:
    return git(top, "rev-parse", "HEAD")[1].strip()


def approval_problem(top: Path, cfg: dict) -> str | None:
    """None if HEAD is approved (or clean and already merged into the base), else the reason."""
    if dirty(top):
        return "tree has uncommitted/untracked changes, so what would run was not reviewed"
    base = base_ref(top, cfg)
    if base and git(top, "merge-base", "--is-ancestor", "HEAD", base)[0] == 0:
        return None
    if not (STAMPS / f"{head(top)}.json").is_file():
        return f"commit {head(top)[:8]} has no approval"
    return None


def option(name: str) -> str:
    """Value after ``--name`` on the command line, or ""."""
    return sys.argv[sys.argv.index(name) + 1].strip() if name in sys.argv[:-1] else ""


def main() -> int:
    if len(sys.argv) < 3 or sys.argv[1] not in ("check", "approve", "status"):
        print(__doc__)
        return 2
    mode, folder = sys.argv[1], Path(os.path.expanduser(sys.argv[2]))
    code, top = git(folder if folder.is_dir() else folder.parent, "rev-parse", "--show-toplevel")
    if code:
        print(f"not inside a git checkout: {folder}")
        return 2
    top = Path(top.strip())
    cfg = config_for(top, folder)
    if mode == "status":
        why = approval_problem(top, cfg)
        print(why or f"approved: {top.name} @ {head(top)[:8]}")
        return 1 if why else 0
    git(top, "fetch", "-q", "origin")
    fail, warn = checks(top, cfg)
    for item in warn:
        print("WARN", item)
    for item in fail:
        print("FAIL", item)
    if fail:
        print(f"NOT READY: {len(fail)} failure(s)")
        return 1
    if mode == "check":
        print(f"checks pass: {top.name} @ {head(top)[:8]}")
        return 0
    summary = option("--summary")
    if not summary:
        print('approve needs --summary "what was reviewed and fixed"')
        return 2
    must = cfg.get("must_have")  # e.g. {"name": "depmm", "grep": "depmm", "paths": ["experiments", "utils"]}
    value = option("--must-have")
    if must:
        if not (value == "used" or re.match(r"n/a: \S", value)):
            print(f'approve needs --must-have used   or   --must-have "n/a: <why {must["name"]} does not apply>"')
            return 2
        if (
            value == "used"
            and git(top, "grep", "-qI", must.get("grep", must["name"]), "HEAD", "--", *must.get("paths", ["."]))[0]
        ):
            print(f"--must-have used, but nothing committed refers to {must['name']}")
            return 2
    STAMPS.mkdir(parents=True, exist_ok=True)
    stamp = {
        "checkout": str(top),
        "commit": head(top),
        "time": time.strftime("%F %T %Z"),
        "summary": summary,
        "must_have": value,
        "warnings": warn,
    }
    (STAMPS / f"{head(top)}.json").write_text(json.dumps(stamp, indent=1))
    print(f"APPROVED: {top.name} @ {head(top)[:8]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
