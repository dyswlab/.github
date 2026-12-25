#!/usr/bin/env python3
"""检查仓库里的文件行数：单个文件一般不超过 1000 行，规范见 CONTRIBUTING.md。

只看 git 管着的文本文件。二进制文件自动跳过；构建产物、第三方打包文件、数据文件这类
不用拆的，写进 .github/line-limit-ignore，一行一个 glob，# 开头是注释。

    python3 scripts/check_lines.py            # 查整个仓库
    python3 scripts/check_lines.py --max 800  # 换个上限看看
"""
from __future__ import annotations

import argparse
import fnmatch
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IGNORE_FILE = ROOT / ".github" / "line-limit-ignore"
DEFAULT_MAX = 1000


def ignore_patterns() -> list[str]:
    if not IGNORE_FILE.exists():
        return []
    out = []
    for line in IGNORE_FILE.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            out.append(line)
    return out


def ignored(path: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatch(path, p) for p in patterns)


def count_lines(path: Path) -> int | None:
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if b"\0" in data[:8192]:
        return None
    return data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--max", type=int, default=DEFAULT_MAX)
    args = ap.parse_args()

    files = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True
    ).stdout.decode("utf-8").split("\0")
    patterns = ignore_patterns()
    over = []
    for rel in files:
        if not rel or ignored(rel, patterns):
            continue
        p = ROOT / rel
        if not p.is_file():
            continue
        n = count_lines(p)
        if n is not None and n > args.max:
            over.append((n, rel))

    if not over:
        print(f"没有超过 {args.max} 行的文件")
        return 0
    for n, rel in sorted(over, reverse=True):
        print(f"::error file={rel}::{rel} 有 {n} 行，超过 {args.max} 行，按功能拆成几个文件")
    print(f"{len(over)} 个文件超过 {args.max} 行。确实不该拆的，比如构建产物和数据文件，写进 .github/line-limit-ignore")
    return 1


if __name__ == "__main__":
    sys.exit(main())
