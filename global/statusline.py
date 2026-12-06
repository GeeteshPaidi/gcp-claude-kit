"""Status line: model, context used, git branch, plus any ``statusline`` commands from the project's .claude/kit.json.

Copy to ~/.claude/statusline.py and point settings.json "statusLine" at it (see settings.reference.json).
"""

import json
import os
import subprocess
import sys
from pathlib import Path


def run(command: str, cwd: str) -> str:
    """First line of a command's output, or "?" when it fails or takes too long."""
    try:
        result = subprocess.run(command, shell=True, cwd=cwd, capture_output=True, text=True, timeout=3)
        return (result.stdout.strip().splitlines() or ["?"])[0]
    except Exception:
        return "?"


try:
    data = json.load(sys.stdin)
except Exception:
    data = {}
cwd = (data.get("workspace") or {}).get("project_dir") or data.get("cwd") or os.getcwd()
used = (data.get("context_window") or {}).get("total_input_tokens") or 0
parts = [(data.get("model") or {}).get("display_name", "?"), f"ctx {used // 1000}k"]
branch = run("git branch --show-current 2>/dev/null", cwd)
if branch not in ("?", ""):
    parts.append(branch)
try:
    config = json.loads((Path(cwd) / ".claude" / "kit.json").read_text(encoding="utf-8"))
except Exception:
    config = {}
parts += [run(command, cwd) for command in config.get("statusline", [])]
print(" | ".join(parts))
