"""Compare committed paths in locally available Git refs. Python 3.11+, no dependencies."""

import argparse
from dataclasses import dataclass
from fnmatch import fnmatchcase
from io import TextIOWrapper
from itertools import combinations
import os
import subprocess
import sys


# Keep the first group aligned with deploy/cloud/release/ship.py. Extra hints below
# cover entry points and secrets worth checking even outside that release gate.
SENSITIVE = (
    "wrangler.toml", "backend/railway*.toml", "backend/migrations/*", "deploy/*",
    "backend/sql/*", "backend/admin/access.py", "backend/deploy/*",
    "backend/Dockerfile.railway", "backend/requirements*.txt",
    "edge/*", ".github/workflows/*", "backend/Dockerfile", "backend/alembic.ini",
    "backend/app/production.py", "backend/app/database.py", "backend/scripts/publish_r2.py",
    "backend/app/api/browser_security.py", "backend/scripts/migration*.py", "backend/scripts/backup*.py",
    ".env", ".env.*", "*/.env", "*/.env.*", "frontend/package*.json",
)


def sensitive_path(path: str) -> bool:
    # A file or symlink can replace a directory. Git's directory pathspec also
    # covers that exact name, even when it no longer has any children.
    return any(fnmatchcase(path, pattern) or path == pattern.removesuffix("/*")
               for pattern in SENSITIVE)


def git(*args: str) -> bytes:
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1",
               GIT_ALLOW_PROTOCOL="", GIT_NO_REPLACE_OBJECTS="1")
    result = subprocess.run(
        ["git", "--no-pager", "-c", "core.fsmonitor=false",
         "-c", "core.warnAmbiguousRefs=true", *args],
        env=env, stdin=subprocess.DEVNULL, capture_output=True,
    )
    # In particular, rev-parse can succeed with an ambiguous short name.
    if result.returncode or result.stderr:
        raise ValueError(f"git {args[0]} 失败或有警告，请核对本地引用和对象是否完整")
    return result.stdout


def resolve(ref: str) -> str:
    if ref.startswith("-") or "=" in ref:
        raise ValueError(f"引用名不能以 - 开头或含有 = 号 {ref!r}")
    try:
        git("check-ref-format", "--allow-onelevel", ref)
        return git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()
    except ValueError:
        raise ValueError(f"无法唯一解析本地提交 {ref!r}，请使用完整引用名或提交号") from None


@dataclass(frozen=True)
class Change:
    code: str
    other: str = ""

    @property
    def present(self) -> bool:
        return self.code not in {"D", "R-"}

    def __str__(self) -> str:
        if self.code == "R-":
            return f"移出 → {self.other!r}"
        if self.code == "R+":
            return f"移入 ← {self.other!r}"
        return self.code


def changes(start: str, end: str) -> dict[str, Change]:
    raw = git("diff-tree", "-r", "--no-commit-id", "--name-status", "-z", "-M50%",
              "--no-relative", "--ignore-submodules=none", "--no-ext-diff", "--no-textconv",
              start, end, "--")
    # Decode only after splitting. Git paths can contain tabs, newlines and non-UTF-8 bytes.
    fields = iter(part.decode("utf-8", "surrogateescape") for part in raw.split(b"\0")[:-1])
    paths = {}
    for status in fields:
        path = next(fields)
        if status.startswith("R"):
            new = next(fields)
            paths[path] = Change("R-", new)
            paths[new] = Change("R+", path)
        else:
            paths[path] = Change(status)
    return paths


def counts(left: str, right: str, *exclude: str) -> tuple[int, int]:
    raw = git("rev-list", "--left-right", "--count", f"{left}...{right}", *exclude)
    a, b = raw.split()
    return int(a), int(b)


@dataclass
class Review:
    name: str
    tip: str
    fork: str
    behind: int
    ahead: int
    paths: dict[str, Change]


def review(base: str, ref: str) -> Review:
    tip = resolve(ref)
    try:
        forks = git("merge-base", "--all", base, tip).decode().split()
    except ValueError:
        raise ValueError(f"{ref!r} 找不到共同祖先，请核对仓库和历史是否完整") from None
    if len(forks) != 1:
        raise ValueError(f"{ref!r} 有多个最佳共同祖先，请人工核对比较起点")
    behind, ahead = counts(base, tip)
    return Review(ref, tip, forks[0], behind, ahead, changes(forks[0], tip))


def overlaps(left: dict[str, Change], right: dict[str, Change]) -> list[str]:
    matches = [f"{p!r} ({left[p]} / {right[p]})" for p in sorted(left.keys() & right.keys())]
    # A file added as "x" on one side can obstruct "x/y" on the other.
    for files, nested in ((left, right), (right, left)):
        for path in sorted(nested):
            if not nested[path].present:
                continue
            parent = path
            while "/" in parent:
                parent = parent.rpartition("/")[0]
                if parent in files and files[parent].present:
                    matches.append(f"文件与目录 {parent!r} ↔ {path!r}")
    return matches


def parse_scopes(refs: list[str], declarations: list[str]) -> dict[str, list[str]]:
    scopes: dict[str, list[str]] = {name: [] for name in refs}
    if len(scopes) != len(refs):
        raise ValueError("请勿重复指定同一引用")
    for declaration in declarations:
        ref, _, path = declaration.partition("=")
        if ref not in scopes or any(p in {"", ".", ".."} for p in path.removesuffix("/").split("/")):
            raise ValueError(f"范围应为待审引用=仓库相对路径 {declaration!r}")
        scopes[ref].append(path)
    return scopes


def report(base_ref: str, scopes: dict[str, list[str]]) -> int:
    if git("rev-parse", "--is-shallow-repository").strip() == b"true":
        raise ValueError("浅克隆可能缺少共同祖先，请在历史完整的本地仓库运行")
    base = resolve(base_ref)
    reviews = [review(base, name) for name in scopes]
    print(f"基线 {base_ref!r} {base}")
    print("路径交集只提示可能冲突。无交集仍需检查接口、依赖和测试。")
    violations = 0
    for item in reviews:
        print(f"\n{item.name!r} {item.tip}")
        print(f"  共同祖先 {item.fork} · 领先 {item.ahead} 个提交 · 落后 {item.behind} 个提交")
        if not item.ahead:
            print("  基线已包含该提交")
        allowed = scopes[item.name]
        print("  允许范围 " + (", ".join(map(repr, allowed)) or "未声明，跳过范围检查"))
        if not item.paths:
            print("  无净变更")
        for path, action in sorted(item.paths.items()):
            sensitive = sensitive_path(path)
            outside = bool(allowed) and not any(
                path.startswith(p) if p.endswith("/") else path == p for p in allowed
            )
            violations += int(outside)
            flags = (" [生产敏感]" if sensitive else "") + (" [超出范围]" if outside else "")
            print(f"  {path!r} {action}{flags}")
        if item.behind and item.paths:
            shared = overlaps(item.paths, changes(item.fork, base))
            print("  与基线新增改动的交集 " + ("\n    ".join(shared) or "未发现"))

    for a, b in combinations(reviews, 2):
        print(f"\n{a.name!r} ↔ {b.name!r}")
        if a.tip == b.tip:
            print("  指向同一提交")
        elif a.ahead and b.ahead:
            unique_a, unique_b = counts(a.tip, b.tip, "--not", base)
            if not unique_a or not unique_b:
                outer, inner = (b, a) if not unique_a else (a, b)
                print(f"  可能叠加，{outer.name!r} 包含 {inner.name!r} 的全部待审提交")
            elif a.ahead > unique_a:
                print(f"  共享 {a.ahead - unique_a} 个基线外提交，请核对分支起点")
        shared = overlaps(a.paths, b.paths)
        print("  路径交集 " + ("\n    ".join(shared) or "未发现"))
    print(f"\n超出声明范围的路径共 {violations} 项")
    return int(violations > 0)


if __name__ == "__main__":
    if isinstance(sys.stdout, TextIOWrapper):
        sys.stdout.reconfigure(errors="backslashreplace")
    parser = argparse.ArgumentParser(description="只读比较本地 Git 提交，检查范围、分支关系和路径交集。")
    parser.add_argument("--base", required=True, help="本地基线引用或提交号，如 origin/main")
    parser.add_argument("refs", metavar="REF", nargs="+", help="待审引用或提交号")
    parser.add_argument("--scope", action="append", default=[], metavar="REF=PATH",
                        help="允许改动的文件或以 / 结尾的目录，可重复。未声明则跳过")
    args = parser.parse_intermixed_args()
    try:
        sys.exit(report(args.base, parse_scopes(args.refs, args.scope)))
    except (OSError, ValueError) as error:
        parser.error(str(error))
