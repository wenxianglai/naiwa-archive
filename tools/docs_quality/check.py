"""离线检查奶蛙档案馆的 Markdown 文档。只读文件，不执行文档中的命令。"""

import argparse
import json
import re
from pathlib import Path
from typing import Iterator
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[2]
SOURCES = ("*.md", "frontend/*.md", "backend/migrations/*.md", "tools/*/README.md",
           "docs/*.md", "docs/*/*.md", "docs/quality/*/*.md")
SHELLS = {"", "sh", "bash", "zsh", "shell", "console", "powershell", "pwsh"}
INLINE = re.compile(r"(`+)(.+?)\1")
# 从 ]( 开始匹配，以便同时检查 [![说明](图片)](目标) 的两个路径。
LINK = re.compile(r"""\]\(\s*(<[^<>]*>|(?:[^\s()<>]|\([^()]*\))+)(?:\s+["'][^"']*["'])?\s*\)""")
PREFIX = r"--prefix(?:\s+|=)(\S+)"
RUN = re.compile(rf"^(npm|bun)\s+(?:{PREFIX}\s+)?"
                 rf"""(?:run\s+['"]?([\w:.-]+)['"]?|(test|ci))(?:\s+{PREFIX})?(?:\s|$)""")
ENTRY = re.compile(r"(?:node|uv run|(?:\.venv/bin/)?python3?(?:\s+-[ISB]+)*)\s+(?:\./)?"
                   r"((?:frontend|backend|deploy|tools)/(?:[\w-]+/)*[\w.-]+\.(?:mjs|py))\b")


def project_path(root: Path, name: str | Path) -> Path:
    path = (root / name).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"路径超出仓库 {name}")
    return path


def lines(path: Path) -> Iterator[tuple[int, str, bool]]:
    """给出行号、原文及是否为命令行。跳过 JSON、目录树等代码示例。"""
    fence = ""
    shell = False
    comment = False
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if fence:
            if re.fullmatch(rf" {{0,3}}{fence}+\s*", line):
                fence = ""
            elif shell:
                yield number, line, True
            continue
        if comment:
            if "-->" not in line:
                continue
            comment = False
            line = line.partition("-->")[2]
        line = re.sub(r"<!--.*?-->", "", line)
        if "<!--" in line:
            comment = True
            line = line.partition("<!--")[0]
        if match := re.match(r" {0,3}(`{3,}|~{3,})\s*(\S*)", line):
            fence, language = match.groups()
            shell = language.lower() in SHELLS
        else:
            yield number, line, False


def anchors(path: Path) -> set[str]:
    ids = set()
    for _, line, shell in lines(path):
        if shell:
            continue
        ids.update(re.findall(r"""<a\s+(?:id|name)=["']([^"']+)["']""", INLINE.sub("", line)))
        if heading := re.match(r" {0,3}#{1,6}\s+(.*)", line):
            title = re.sub(r"\[([^]]+)\]\([^)]*\)", r"\1", heading[1]).strip()
            slug = re.sub(r"[^\w -]", "", title.lower()).strip().replace(" ", "-")
            candidate = slug
            suffix = 1
            while candidate in ids:
                candidate = f"{slug}-{suffix}"
                suffix += 1
            ids.add(candidate)
    return ids


def link_problem(root: Path, source: Path, href: str, cache: dict[Path, set[str]]) -> str | None:
    if href.startswith("//") or re.match(r"[a-zA-Z][\w+.-]*:", href):
        return None
    url, _, fragment = href.partition("#")
    name = unquote(re.sub(r"\\([()_*.-])", r"\1", url.partition("?")[0]))
    if name.startswith("/"):
        target = root / name.lstrip("/")
    else:
        target = source.parent / name if name else source
    target = target.resolve()
    if not target.is_relative_to(root):
        return f"链接超出仓库 {href}"
    if not target.exists():
        return f"找不到链接目标 {href}"
    if fragment and target.is_file() and target.suffix.lower() == ".md":
        if target not in cache:
            cache[target] = anchors(target)
        if unquote(fragment) not in cache[target]:
            return f"找不到锚点 {href}"
    return None


def command_problems(command: str, root: Path, scripts: dict[str, set[str]]) -> Iterator[str]:
    command = command.strip().removeprefix("$ ")
    if command.startswith("#"):
        return
    if match := RUN.match(command):
        tool, before, name, shorthand, after = match.groups()
        if tool == "bun" and shorthand:
            return  # bun test 等是内置命令。
        # 本仓库约定从根目录运行 Bun、从 frontend/ 运行 npm。
        folder = "frontend" if tool == "npm" else "."
        if prefix := after or before:
            folder = Path(prefix.strip("'\"").replace("\\", "/")).as_posix()
        if folder not in scripts:
            yield f"未识别的包目录 {folder}"
        elif shorthand == "ci":
            if not project_path(root, Path(folder) / "package-lock.json").is_file():
                yield f"npm ci 缺少 {(Path(folder) / 'package-lock.json').as_posix()}"
        elif (name or shorthand) not in scripts[folder]:
            yield f"{(Path(folder) / 'package.json').as_posix()} 未定义脚本 {name or shorthand}"

    for filename in re.findall(r"(?<![\w./-])(?:backend/)?(requirements[\w-]*\.txt)\b", command):
        if not project_path(root, f"backend/{filename}").is_file():
            yield f"找不到依赖清单 backend/{filename}"
    entry = ENTRY.match(command)
    if entry and not project_path(root, entry[1]).is_file():
        yield f"找不到入口文件 {entry[1]}"


def check(root: Path, files: list[Path]) -> Iterator[str]:
    def read_json(name: str):
        return json.loads(project_path(root, name).read_text(encoding="utf-8"))

    scripts = {folder: set(read_json(f"{folder}/package.json")["scripts"]) for folder in (".", "frontend")}
    tasks = {task["label"] for task in read_json(".vscode/tasks.json")["tasks"]}
    workflow = project_path(root, ".github/workflows/ci.yml").read_text(encoding="utf-8")
    versions = re.findall(r"""(?m)^\s*(node|python)-version:\s*['"]?(\d+(?:\.\d+)*)['"]?\s*$""", workflow)
    cache: dict[Path, set[str]] = {}
    for file in files:
        source = project_path(root, file)
        if source.suffix.lower() != ".md" or not source.is_file():
            raise ValueError(f"请指定仓库中的 Markdown 文件 {file}")
        relative = source.relative_to(root).as_posix()
        for number, line, shell in lines(source):
            where = f"{relative}:{number}"
            if not shell:
                for href in dict.fromkeys(LINK.findall(INLINE.sub("", line))):
                    if problem := link_problem(root, source, href.strip("<>"), cache):
                        yield f"{where} {problem}"
                for label in re.findall(r"\bNaiwa: [A-Za-z][A-Za-z0-9 ()-]*", line):
                    if label.rstrip() not in tasks:
                        yield f"{where} .vscode/tasks.json 未定义任务 {label.rstrip()}"
            if relative == "README.md":
                for tool, version in re.findall(r"(?<!\w)(Node\.js|Python|--python) (\d+(?:\.\d+)*)", line):
                    key = "node" if tool == "Node.js" else "python"
                    pins = {value for name, value in versions if name == key}
                    if pins and version not in pins:
                        yield f"{where} {tool} {version} 与 ci.yml 使用的 {', '.join(sorted(pins))} 不同"
            commands = [line] if shell else [m[2] for m in INLINE.finditer(line)]
            for command in commands:
                for problem in command_problems(command, root, scripts):
                    yield f"{where} {problem}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", type=Path, nargs="*", help="要检查的 .md 文件，路径相对于仓库根目录")
    args = parser.parse_args(argv)
    try:
        files = sorted(set(args.files or [file for pattern in SOURCES for file in ROOT.glob(pattern)]))
        if not files:
            parser.error("未找到 Markdown 文档")
        problems = list(check(ROOT, files))
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        parser.error(f"无法读取文档或项目配置 {exc}")
    for problem in problems:
        print(problem)
    print(f"检查了 {len(files)} 份文档，发现 {len(problems)} 处问题。")
    return int(bool(problems))


if __name__ == "__main__":
    raise SystemExit(main())
