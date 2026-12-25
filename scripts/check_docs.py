#!/usr/bin/env python3
"""检查 Markdown 文档是否符合 CONTRIBUTING.md 里的文档规范。

只看 git 管着的 .md 文件，代码块里的内容不查。CHANGELOG.md 由发版脚本生成，不查。
确实要例外的写进 .github/docs-check-ignore，一行写一个 glob，后面可以跟规则名，
不跟就是全部规则都不查，# 开头是注释。四个仓库共用，在 infra 仓库改，再用 scripts/sync_shared.py 同步。

    python3 scripts/check_docs.py
"""
from __future__ import annotations

import fnmatch
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
IGNORE_FILE = ROOT / ".github" / "docs-check-ignore"

FENCE = re.compile(r"\s*(```+|~~~+)\s*(\S*)")
HEADING = re.compile(r"(#{1,6})\s+(.*?)\s*$")
LINK = re.compile(r"(!?)\[(?:[^\[\]]|\[[^\]]*\])*\]\(<?([^()\s>]+)>?\)")
PAREN = re.compile(r"（([^（）]*)）")
SECTION_REF = re.compile(r"(?:\.md[^)\s]*[)`]?\s*的?|[见按照])\s*第\s*[一二三四五六七八九十\d.]+\s*节|§\s*\d")
FILE_NAME = re.compile(r"[a-z0-9]+(?:[-.][a-z0-9]+)*\.md|[A-Z]+\.md|pull_request_template\.md")
# 「昵称（姓名）」是固定的显示格式；编号、数量、版本号这类数据可以放括号里
PAREN_OK = re.compile(r"姓名|[\d\sA-Za-z.,、%+~–-]*\d[\d\sA-Za-z.,、%+~–-]*")


def tracked() -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True)
    return [f for f in out.stdout.decode("utf-8").split("\0") if f]


def load_ignore() -> list[tuple[str, str]]:
    if not IGNORE_FILE.exists():
        return []
    rows = []
    for line in IGNORE_FILE.read_text(encoding="utf-8").splitlines():
        parts = line.split("#", 1)[0].split()
        if parts:
            rows.append((parts[0], parts[1] if len(parts) > 1 else "*"))
    return rows


def slug(title: str) -> str:
    """按 GitHub 的规则把标题变成锚点。"""
    title = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", title)
    title = re.sub(r"[`*]", "", title).strip().lower()
    return re.sub(r"\s", "-", re.sub(r"[^\w\s-]", "", title))


class Doc:
    def __init__(self, path: str):
        self.path = path
        self.lines: list[tuple[int, str]] = []
        self.heads: list[tuple[int, int, str]] = []
        self.bare_fences: list[int] = []
        fence = ""
        in_list, blank = False, True
        for no, line in enumerate((ROOT / path).read_text(encoding="utf-8").splitlines(), 1):
            m = FENCE.match(line)
            if m and not fence:
                fence = m[1]
                if not m[2]:
                    self.bare_fences.append(no)
                continue
            if fence:
                if m and m[1].startswith(fence) and not m[2]:
                    fence = ""
                continue
            self.lines.append((no, line))
            if re.match(r"\s*(?:[-*]|\d+\.)\s", line):
                in_list = True
            elif line.strip() and not line.startswith(" "):
                in_list = False
            if line.startswith("    ") and blank and not in_list:
                self.bare_fences.append(no)
            blank = not line.strip()
            if h := HEADING.match(line):
                self.heads.append((no, len(h[1]), h[2]))
        seen: dict[str, int] = {}
        self.anchors: set[str] = set()
        for _, _, title in self.heads:
            s = slug(title)
            n = seen.get(s, 0)
            seen[s] = n + 1
            self.anchors.add(f"{s}-{n}" if n else s)


def check(doc: Doc, docs: dict[str, Doc], files: set[str], linked: set[str]):
    """逐条产出 行号、规则名、说明。"""
    if not FILE_NAME.fullmatch(Path(doc.path).name):
        yield 1, "name", "文件名用小写英文加连字符"
    if (n := sum(level == 1 for _, level, _ in doc.heads)) != 1:
        yield 1, "heading", f"一级标题要有且只有一个，现在有 {n} 个"
    for (_, a, _), (no, b, title) in zip(doc.heads, doc.heads[1:]):
        if b > a + 1:
            yield no, "heading", f"标题跳级：{title}"
    for no in doc.bare_fences:
        yield no, "fence", "代码块用 ``` 围起来并写语言，命令用 bash，示意图和输出用 text"

    for no, raw in doc.lines:
        for m in LINK.finditer(re.sub(r"`[^`]*`", lambda c: "x" * len(c[0]), raw)):
            url = m[2]
            if re.match(r"[a-z][a-z0-9+.-]*:|/|\{", url):
                continue
            rel, _, anchor = url.partition("#")
            target = doc.path
            if rel:
                try:
                    target = str((ROOT / doc.path).parent.joinpath(unquote(rel)).resolve().relative_to(ROOT))
                except ValueError:
                    yield no, "link", f"链接指到仓库外面：{url}"
                    continue
            linked.add(target)
            if target not in files:
                yield no, "link", f"链接的文件不存在：{url}"
            elif anchor and target in docs and unquote(anchor) not in docs[target].anchors:
                yield no, "link", f"链接的小节不存在：{url}"
        if SECTION_REF.search(raw):
            yield no, "section", "引用别处的小节写标题，不写第几节"
        text = re.sub(r"`[^`]*`", "", raw)
        for m in PAREN.finditer(text):
            if not PAREN_OK.fullmatch(m[1]):
                yield no, "paren", f"不用括号补充说明：{m[0]}"
        if re.search(r"[“”]", text):
            yield no, "quote", "中文引号用「」"


def main() -> int:
    names = tracked()
    files = set(names) | {str(p) for f in names for p in Path(f).parents}
    ignore = load_ignore()

    def skipped(path: str, rule: str) -> bool:
        return any(r in ("*", rule) and fnmatch.fnmatch(path, g) for g, r in ignore)

    docs = {
        f: Doc(f) for f in names
        if f.endswith(".md") and Path(f).name != "CHANGELOG.md" and not skipped(f, "*") and (ROOT / f).is_file()
    }
    linked: set[str] = set()
    bad = [
        (path, no, rule, msg)
        for path, doc in docs.items()
        for no, rule, msg in check(doc, docs, files, linked)
    ]
    # 链到目录等于链到目录里的 README
    linked |= {f"{d}/README.md" for d in linked}
    bad += [
        (path, 1, "orphan", "没有任何文档链到它，登记到文档目录里")
        for path in docs if path not in linked and path != "README.md"
    ]
    bad = [b for b in bad if not skipped(b[0], b[2])]
    for path, no, rule, msg in sorted(bad):
        print(f"::error file={path},line={no}::{path}:{no} [{rule}] {msg}")
    if bad:
        print(f"{len(bad)} 处不符合文档规范，规范见 CONTRIBUTING.md")
        return 1
    print(f"{len(docs)} 篇文档都符合规范")
    return 0


if __name__ == "__main__":
    sys.exit(main())
