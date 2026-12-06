"""
Flags comment and docstring lines over a max width. Detection only - does not
rewrite anything. Run manually or point a Haiku subagent at its output to fix
the flagged lines while preserving meaning.

Usage:
    python scripts/check_comment_width.py <file_or_dir> [<file_or_dir> ...]
    python scripts/check_comment_width.py --max-width 100 src/plpar/lost_sales/lost_sales_calculator.py
"""

from __future__ import annotations

import argparse
import sys
import tokenize
from pathlib import Path

DEFAULT_MAX_WIDTH = 88


def find_violations(path: Path, max_width: int) -> list[tuple[int, int, str]]:
    """
    returns (line_number, length, line_text) for each comment/docstring line over max_width
    """

    violations = []
    with open(path, "rb") as f:
        tokens = tokenize.tokenize(f.readline)
        for tok in tokens:
            if tok.type not in (tokenize.COMMENT, tokenize.STRING):
                continue
            # docstrings are STRING tokens only when they're statement-level, but
            # any multi-line STRING token catches those and regular string literals alike
            for offset, line_text in enumerate(tok.string.splitlines()):
                lineno = tok.start[0] + offset
                length = len(line_text)
                if length > max_width:
                    violations.append((lineno, length, line_text.strip()))
    return violations


def iter_py_files(paths: list[str]):
    for p in paths:
        path = Path(p)
        if path.is_dir():
            yield from path.rglob("*.py")
        elif path.suffix == ".py":
            yield path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("paths", nargs="+")
    parser.add_argument("--max-width", type=int, default=DEFAULT_MAX_WIDTH)
    args = parser.parse_args()

    total = 0
    for file_path in iter_py_files(args.paths):
        try:
            violations = find_violations(file_path, args.max_width)
        except (tokenize.TokenError, SyntaxError) as e:
            print(f"skip {file_path}: {e}", file=sys.stderr)
            continue
        for lineno, length, text in violations:
            print(f"{file_path}:{lineno}: {length} chars: {text}")
            total += 1

    if total:
        print(f"\n{total} line(s) over {args.max_width} chars", file=sys.stderr)
        sys.exit(1)
    print(f"all comment/docstring lines within {args.max_width} chars", file=sys.stderr)


if __name__ == "__main__":
    main()
