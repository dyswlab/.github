#!/usr/bin/env python3
"""本机发版：按 Conventional Commits 算版本号、写 CHANGELOG、走 PR 合并、打 tag、建 GitHub Release。

用法：在仓库根目录执行，需要 git 和已登录的 gh。

    python scripts/release.py              # 预览：下一个版本号和这次的更新日志，不改任何东西
    python scripts/release.py --yes        # 执行发版
    python scripts/release.py --as 1.0.0 --yes   # 指定版本号

执行时：检查 main 上的 CI → 从最新 origin/main 切 release/vX.Y.Z 分支 → 改版本号和 CHANGELOG.md →
开 PR 并以 merge commit 合并 → 在合并提交上打有注释的 tag vX.Y.Z 并推送 → 建 GitHub Release。
中途断了就重跑同一条命令，会从断的地方接着做。推送 tag 会触发仓库里监听 v* tag 的工作流，比如部署。规范见 CONTRIBUTING.md 第五节。
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "scripts" / "release.json"

TYPE_RE = re.compile(r"^(?P<type>[a-z]+)(?:\((?P<scope>[^)]*)\))?(?P<bang>!)?: (?P<subject>.+)$")
SECTIONS = [("feat", "新功能"), ("fix", "修复"), ("perf", "性能"), ("revert", "回退"), ("refactor", "重构")]
RELEASABLE = {"feat", "fix", "perf", "revert", "refactor"}
SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def run(*args: str, check: bool = True, capture: bool = True, env: dict | None = None) -> str:
    res = subprocess.run(
        args, cwd=ROOT, text=True, encoding="utf-8", check=False,
        stdout=subprocess.PIPE if capture else None, stderr=subprocess.PIPE if capture else None,
        env={**os.environ, **(env or {})},
    )
    if check and res.returncode != 0:
        sys.exit(f"命令失败：{' '.join(args)}\n{(res.stderr or '').strip()}")
    return (res.stdout or "").strip()


def die(msg: str) -> None:
    sys.exit(f"发版中止：{msg}")


def load_config() -> dict:
    if not CONFIG.exists():
        die(f"没有 {CONFIG.relative_to(ROOT)}")
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def last_tag(ref: str) -> str | None:
    """已并入 ref 的最大版本 tag。只认 vX.Y.Z，v1、v2-beta 这类别的 tag 不参与。"""
    tags = [t for t in run("git", "tag", "--merged", ref, "--list", "v*").split() if SEMVER.match(t[1:])]
    return max(tags, key=lambda t: tuple(map(int, t[1:].split("."))), default=None)


def commits_since(base: str | None, ref: str) -> list[dict]:
    rng = f"{base}..{ref}" if base else ref
    raw = run("git", "log", "--no-merges", "--format=%H%x1f%s%x1f%b%x1e", rng)
    out = []
    for rec in raw.split("\x1e"):
        rec = rec.strip("\n")
        if not rec:
            continue
        sha, subject, body = (rec.split("\x1f") + ["", ""])[:3]
        m = TYPE_RE.match(subject.strip())
        out.append({
            "sha": sha,
            "subject": subject.strip(),
            "type": m["type"] if m else None,
            "scope": (m["scope"] or "") if m else "",
            "desc": m["subject"] if m else subject.strip(),
            "breaking": bool(m and m["bang"]) or "BREAKING CHANGE:" in body or "BREAKING-CHANGE:" in body,
            "release_as": (re.search(r"^Release-As:\s*(\S+)", body, re.MULTILINE) or [None, None])[1],
        })
    return out


def next_version(cur: str, commits: list[dict]) -> str | None:
    major, minor, patch = map(int, SEMVER.match(cur).groups())
    if any(c["breaking"] for c in commits):
        return f"{major + 1}.0.0"
    if any(c["type"] == "feat" for c in commits):
        return f"{major}.{minor + 1}.0"
    if any(c["type"] in RELEASABLE for c in commits):
        return f"{major}.{minor}.{patch + 1}"
    return None


def changelog_section(version: str, prev: str | None, commits: list[dict], repo: str) -> str:
    today = dt.datetime.now().astimezone().date().isoformat()
    compare = f"https://github.com/{repo}/compare/{prev}...v{version}" if prev else f"https://github.com/{repo}/releases/tag/v{version}"
    lines = [f"## [{version}]({compare}) ({today})", ""]
    breaking = [c for c in commits if c["breaking"]]
    groups = [("破坏性变更", breaking)] + [(name, [c for c in commits if c["type"] == t]) for t, name in SECTIONS]
    for name, items in groups:
        if not items:
            continue
        lines += [f"### {name}", ""]
        for c in items:
            scope = f"**{c['scope']}：** " if c["scope"] else ""
            lines.append(f"- {scope}{c['desc']} ([{c['sha'][:7]}](https://github.com/{repo}/commit/{c['sha']}))")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def bump_files(cfg: dict, version: str) -> list[str]:
    changed = []
    for item in cfg.get("version_files", []):
        p = ROOT / item["path"]
        text = p.read_text(encoding="utf-8")
        kind = item["kind"]
        if kind == "text":
            new = version + "\n"
        elif kind == "package_json":
            new, n = re.subn(r'^(  "version":\s*")[^"]+(")', rf"\g<1>{version}\g<2>", text, count=1, flags=re.MULTILINE)
            if n != 1:
                die(f"{item['path']} 里找不到顶层 version")
        elif kind == "package_lock":
            data = json.loads(text)
            data["version"] = version
            data.setdefault("packages", {}).setdefault("", {})["version"] = version
            new = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        elif kind == "pyproject":
            new, n = re.subn(r'(\[project\][^\[]*?^version\s*=\s*")[^"]+(")', rf"\g<1>{version}\g<2>", text, count=1, flags=re.MULTILINE | re.DOTALL)
            if n != 1:
                die(f"{item['path']} 的 [project] 里找不到 version")
        elif kind == "python":
            new, n = re.subn(r'^(__version__\s*=\s*")[^"]+(")', rf"\g<1>{version}\g<2>", text, count=1, flags=re.MULTILINE)
            if n != 1:
                die(f"{item['path']} 里找不到 __version__")
        elif kind == "readme_badge":
            new, n = re.subn(r"(img\.shields\.io/badge/release-v)\d+\.\d+\.\d+(-)", rf"\g<1>{version}\g<2>", text, count=1)
            if n != 1:
                die(f"{item['path']} 里找不到版本徽标")
        else:
            die(f"不认识的 kind：{kind}")
        if new != text:
            p.write_text(new, encoding="utf-8", newline="\n")
            changed.append(item["path"])
    return changed


def check_ci(repo: str, sha: str) -> None:
    """main 上名字以 CI 开头的工作流：最近一次跑完的要成功，并且这个提交上不能还有没跑完的。"""
    wfs = json.loads(run("gh", "api", f"repos/{repo}/actions/workflows?per_page=100"))["workflows"]
    bad, pending = [], []
    for w in wfs:
        if w["state"] != "active" or not re.match(r"^CI\b", w["name"]):
            continue
        runs = json.loads(run("gh", "api", f"repos/{repo}/actions/workflows/{w['id']}/runs?branch=main&event=push&per_page=5"))["workflow_runs"]
        if any(r["head_sha"] == sha and r["status"] != "completed" for r in runs):
            pending.append(w["name"])
            continue
        done = [r for r in runs if r["status"] == "completed"]
        if not done:
            continue
        last = done[0]
        print(f"  {w['name']}：{last['conclusion']}，提交 {last['head_sha'][:7]}")
        if last["conclusion"] not in ("success", "skipped"):
            bad.append(f"{w['name']} {last['html_url']}")
    if pending:
        die(f"main 最新提交上这些 CI 还没跑完：{'、'.join(pending)}。等跑完再发")
    if bad:
        die(f"main 上这些 CI 没通过：{'、'.join(bad)}。修好再发；紧急时可加 --skip-ci-check，不推荐")


def remote_has(ref: str) -> bool:
    return bool(run("git", "ls-remote", "origin", ref))


def unfinished(repo: str, tag: str | None, since: str | None) -> tuple[str, str] | None:
    """上次发版停在半路：发版 PR 已合并但没打 tag，或 tag 没推上去，或没建 Release。返回 (tag, 合并提交)。"""
    rng = f"{tag or since}..origin/main" if tag or since else "origin/main"
    for line in run("git", "log", "--first-parent", "--merges", "--format=%H %P", rng).splitlines():
        merge, _, *others = line.split()
        m = re.match(r"^chore\(release\): (v\d+\.\d+\.\d+)$", run("git", "log", "-1", "--format=%s", others[0]))
        if m:
            return m[1], merge
    # tag 打在发版合并提交上才算本脚本打的，本机随手打的 tag 不能推上去
    if not tag or run("git", "log", "-1", "--format=%s", f"{tag}^{{commit}}^2", check=False) != f"chore(release): {tag}":
        return None
    if remote_has(f"refs/tags/{tag}"):
        known = json.loads(run("gh", "api", f"repos/{repo}/releases?per_page=100"))
        if tag in [x["tag_name"] for x in known]:
            return None
    return tag, run("git", "rev-parse", f"{tag}^{{commit}}")


def finish(repo: str, new_tag: str, merge_sha: str) -> None:
    """打 tag、推送、建 Release。每一步做过就跳过，断在哪里都能重跑。"""
    if not run("git", "tag", "--list", new_tag):
        run("git", "tag", "-a", new_tag, merge_sha, "-m", f"release: {new_tag}")
    if not remote_has(f"refs/tags/{new_tag}"):
        run("git", "push", "--quiet", "origin", f"refs/tags/{new_tag}", env={"XUNLUO_SKIP_TESTS": "1"})
    log = run("git", "show", f"{merge_sha}:CHANGELOG.md", check=False)
    m = re.search(rf"^## \[{re.escape(new_tag[1:])}\][^\n]*\n(.*?)(?=^## \[|\Z)", log, re.MULTILINE | re.DOTALL)
    with tempfile.TemporaryDirectory() as d:
        notes = Path(d) / "notes.md"
        notes.write_text(m[1].strip() + "\n" if m else f"{new_tag}\n", encoding="utf-8")
        rel = run("gh", "release", "create", new_tag, "--repo", repo, "--title", new_tag, "--notes-file", str(notes), "--verify-tag")
    print(f"\n已发版 {new_tag}，合并提交 {merge_sha[:7]}：{rel}")


def open_pr(repo: str, branch: str, new_tag: str, body: str) -> str:
    """开发版 PR，返回编号。上次留下的同名 PR 直接接着用。"""
    owner = repo.split("/")[0]
    old = json.loads(run("gh", "api", f"repos/{repo}/pulls?state=open&base=main&head={owner}:{branch}"))
    if old:
        print(f"接着用上次的发版 PR：{old[0]['html_url']}")
        return str(old[0]["number"])
    with tempfile.TemporaryDirectory() as d:
        notes = Path(d) / "pr.md"
        notes.write_text(body, encoding="utf-8")
        url = run("gh", "pr", "create", "--repo", repo, "--base", "main", "--head", branch,
                  "--title", f"chore(release): {new_tag}", "--body-file", str(notes))
    print(f"发版 PR：{url}")
    return url.rstrip("/").rsplit("/", 1)[-1]


def merge_pr(repo: str, number: str) -> str:
    """合并并返回合并提交。PR 刚开时 GitHub 还在算能不能合并，会先拒绝几次。"""
    for wait in (3, 6, 12, 0):
        sha = run("gh", "api", "-X", "PUT", f"repos/{repo}/pulls/{number}/merge",
                  "-f", "merge_method=merge", "--jq", ".sha", check=not wait)
        if re.fullmatch(r"[0-9a-f]{40}", sha):
            return sha
        # 合并其实成功了、只是回包丢了
        pr = json.loads(run("gh", "api", f"repos/{repo}/pulls/{number}", check=False) or "{}")
        if pr.get("merged"):
            return pr["merge_commit_sha"]
        time.sleep(wait)
    die(f"没拿到 PR {number} 的合并提交，去 GitHub 上看一下；tag 还没打")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--yes", action="store_true", help="真正执行；不加只预览")
    ap.add_argument("--as", dest="as_version", help="指定版本号，如 1.0.0")
    ap.add_argument("--skip-ci-check", action="store_true", help="紧急时用，不检查 main 上的 CI")
    args = ap.parse_args()

    cfg = load_config()
    repo = cfg["repo"]
    run("git", "fetch", "--quiet", "--tags", "origin", "main")
    head = run("git", "rev-parse", "origin/main")
    tag = last_tag("origin/main")
    cur = tag[1:] if tag else cfg["initial_version"]
    base = tag or cfg.get("since")
    half = unfinished(repo, tag, cfg.get("since"))
    if half:
        print(f"上次的 {half[0]} 没发完，合并提交 {half[1][:7]}：接着打 tag、推送、建 Release，不会再算新版本")
        if args.yes:
            finish(repo, *half)
        else:
            print("这是预览。确认无误后加 --yes 执行。")
        return
    commits = commits_since(base, "origin/main")
    forced = args.as_version or next((c["release_as"] for c in commits if c["release_as"]), None)
    version = forced or next_version(cur, commits)

    print(f"仓库 {repo}，上一个版本 {tag or '还没有，起点 ' + cur}，main {head[:7]}，新提交 {len(commits)} 个")
    if not version:
        die("自上个版本以来没有 feat / fix / perf / revert / refactor 提交，不需要发版。确需发版就用 --as 指定版本号")
    if not SEMVER.match(version):
        die(f"版本号 {version} 不是 X.Y.Z")
    new_tag = f"v{version}"
    if run("git", "tag", "--list", new_tag) or remote_has(f"refs/tags/{new_tag}"):
        die(f"tag {new_tag} 已存在")
    section = changelog_section(version, tag, commits, repo)
    print(f"\n下一个版本：{new_tag}\n\n{section}")
    if not args.yes:
        print("这是预览。确认无误后加 --yes 执行。")
        return

    if run("git", "status", "--porcelain"):
        die("工作区有未提交的改动，先提交或暂存")
    if not args.skip_ci_check:
        print("检查 main 上的 CI：")
        check_ci(repo, head)

    branch = f"release/{new_tag}"
    start = run("git", "rev-parse", "--abbrev-ref", "HEAD")
    back = run("git", "rev-parse", "HEAD") if start == "HEAD" else start
    run("git", "switch", "--quiet", "-C", branch, head)
    try:
        changed = bump_files(cfg, version)
        cl = ROOT / "CHANGELOG.md"
        old = cl.read_text(encoding="utf-8") if cl.exists() else ""
        body = old.split("\n", 1)[1].lstrip("\n") if old.startswith("# ") else old
        cl.write_text(f"# 更新日志\n\n{section}\n{body}".rstrip() + "\n", encoding="utf-8", newline="\n")
        run("git", "add", "CHANGELOG.md", *changed)
        run("git", "commit", "--quiet", "-m", f"chore(release): {new_tag}")
        run("git", "push", "--quiet", "--force", "-u", "origin", branch, env={"XUNLUO_SKIP_TESTS": "1"})
        number = open_pr(repo, branch, new_tag, f"本机发版 {new_tag}：只改版本号和 CHANGELOG。\n\n{section}")
        moved = "main 在发版途中又有新提交，它们不在更新日志里，也没查过 CI"
        run("git", "fetch", "--quiet", "origin", "main")
        if run("git", "rev-parse", "origin/main") != head:
            die(f"{moved}。还没合并，重跑一次就会按最新的 main 来")
        merge_sha = merge_pr(repo, number)
        run("gh", "api", "-X", "DELETE", f"repos/{repo}/git/refs/heads/{branch}", check=False)
        run("git", "fetch", "--quiet", "origin", "main")
        if run("git", "rev-parse", f"{merge_sha}^1") != head:
            die(f"{moved}。PR 已合并、tag 还没打，看过没问题再重跑 --yes，会接着打 tag")
        finish(repo, new_tag, merge_sha)
        print("推送 tag 已触发部署工作流，进度见 GitHub Actions。")
    finally:
        # 开始前确认过工作区是干净的，这里丢掉的只会是本脚本改到一半的文件
        detach = ["--detach"] if start == "HEAD" else []
        run("git", "switch", "--quiet", "--force", *detach, back, check=False)
        run("git", "branch", "-D", branch, check=False)


if __name__ == "__main__":
    main()
