"""用临时目录验证检查器，不依赖本机的 Bun、npm、数据库或项目依赖。"""

import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from tools.docs_quality import check


class DocumentationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "repo"
        self.write("package.json", '{"scripts":{"dev:demo":"example","db:status":"example"}}')
        self.write("frontend/package.json", '{"scripts":{"build:admin":"example","test":"example"}}')
        self.write(".vscode/tasks.json", '{"tasks":[{"label":"Naiwa: API (Mock)"}]}')
        self.write(".github/workflows/ci.yml", "  node-version: 24\n  python-version: '3.11'\n")

    def write(self, name, text=""):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def problems(self, text, name="README.md"):
        return list(check.check(self.root, [self.write(name, text)]))

    def test_anchors(self):
        self.write("docs/指南 A.md", "## PR C · Local Admin 人工复核 API\n"
                                   "## 1. 核对 `GET /categories`\n## 1. 核对 GET /categories\n"
                                   "<a id=\"integrity\"></a>\n<a name='backup'></a>\n")
        self.assertEqual(self.problems("""# 系统架构
[架构](#系统架构) [文档](docs/)
[复核](docs/指南%20A.md#pr-c--local-admin-人工复核-api)
[一次](<docs/指南 A.md#1-核对-get-categories>)
[二次](/docs/指南%20A.md?raw=1#1-核对-get-categories-1)
[检查](docs/指南%20A.md#integrity) [备份](docs/指南%20A.md#backup)"""), [])

    def test_broken_links_with_line_numbers(self):
        self.write("README.md", "# 旧标题\n")
        self.assertEqual(self.problems(
            "[![图](missing.svg)](../README.md#新标题)\n"
            "[缺失](#本页) [越界](../../outside.md)\n", "docs/API.md"), [
                "docs/API.md:1 找不到链接目标 missing.svg",
                "docs/API.md:1 找不到锚点 ../README.md#新标题",
                "docs/API.md:2 找不到锚点 #本页",
                "docs/API.md:2 链接超出仓库 ../../outside.md",
            ])

    def test_escaped_filenames_and_quoted_scripts(self):
        self.write("docs/指南 (1).md", "# 示例")
        self.assertEqual(self.problems(r"""[指南](docs/指南%20\(1\).md#%E7%A4%BA%E4%BE%8B)
`npm --prefix ".\frontend" run "build:admin"` `bun run 'db:status'`
`npm --prefix 'frontend' run 'renamed'`"""), [
            "README.md:3 frontend/package.json 未定义脚本 renamed",
        ])

    def test_non_links_and_code_do_not_create_anchors(self):
        self.assertEqual(self.problems("""[站外](https://example.org/#broken) [邮箱](mailto:info@example.org)
[协议相对](//example.org/file) `[代码](skip.md)`
<!-- [草稿](skip.md)
`bun run skip` -->
````text
```
# 跳过
npm run skip
[示例](skip.md)
````
[锚点](#跳过)"""), ["README.md:11 找不到锚点 #跳过"])

    def test_package_scope_and_shell_examples(self):
        self.write("frontend/package-lock.json", "{}")
        self.assertEqual(self.problems("""`bun run db:status -- --json` 与 `npm run build:admin`
~~~sh
$ bun run dev:demo
npm ci
npm test
npm run db:status
~~~
```powershell
npm --prefix frontend run build:admin
bun run build:admin
```"""), [
            "README.md:6 frontend/package.json 未定义脚本 db:status",
            "README.md:10 package.json 未定义脚本 build:admin",
        ])

    def test_tasks_and_prerequisites(self):
        self.write("backend/requirements-dev.txt")
        self.write("frontend/smoke.mjs")
        self.assertEqual(self.problems("""**Naiwa: API (Mock)** 与 `Naiwa: Old Task`
`uv pip install -r backend/requirements-dev.txt`、`node frontend/smoke.mjs`
```sh
# npm run skip
npm ci
uv run --with-requirements requirements-missing.txt python -m uvicorn
uv run backend/scripts/missing.py
python tools/docs_quality/missing.py
```"""), [
            "README.md:1 .vscode/tasks.json 未定义任务 Naiwa: Old Task",
            "README.md:5 npm ci 缺少 frontend/package-lock.json",
            "README.md:6 找不到依赖清单 backend/requirements-missing.txt",
            "README.md:7 找不到入口文件 backend/scripts/missing.py",
            "README.md:8 找不到入口文件 tools/docs_quality/missing.py",
        ])

    def test_python_script_paths_with_interpreter_options(self):
        self.write("tools/dev_diagnostics/check.py")
        self.assertEqual(self.problems("""`python3 -I -S tools/dev_diagnostics/check.py --mode mock`
```sh
python3 -I -S tools/dev_diagnostics/removed.py
python -B ./tools/repo_review/moved.py
.venv/bin/python -ISB tools/dev_diagnostics/missing.py
python3 -I -S -B -m unittest discover -s tools/dev_diagnostics
```"""), [
            "README.md:3 找不到入口文件 tools/dev_diagnostics/removed.py",
            "README.md:4 找不到入口文件 tools/repo_review/moved.py",
            "README.md:5 找不到入口文件 tools/dev_diagnostics/missing.py",
        ])

    def test_npm_ci_prefix_before_and_after(self):
        self.write("frontend/package-lock.json", "{}")
        self.assertEqual(self.problems("""`npm ci --prefix frontend` `npm --prefix=frontend ci`
`npm ci --prefix nowhere`
`npm ci --prefix=.`"""), [
            "README.md:2 未识别的包目录 nowhere",
            "README.md:3 npm ci 缺少 package-lock.json",
        ])

    def test_symlinks_cannot_read_outside_the_repo(self):
        outside = self.write("../outside.md", "# 外部标题")
        link = self.root / "linked.md"
        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("当前文件系统不允许符号链接")
        self.assertEqual(self.problems("[引用](linked.md#外部标题)"), [
            "README.md:1 链接超出仓库 linked.md#外部标题",
        ])
        with self.assertRaisesRegex(ValueError, "路径超出仓库"):
            list(check.check(self.root, [link]))
        config = self.root / ".vscode/tasks.json"
        config.rename(config.with_suffix(".original"))
        config.symlink_to(outside)
        with self.assertRaisesRegex(ValueError, "路径超出仓库"):
            list(check.check(self.root, [self.root / "README.md"]))

    def test_ci_versions_only_in_root_readme(self):
        text = "[Node.js 24](https://nodejs.org/) 和 Python 3.11\nNode.js 22\n`uv run --python 3.12`"
        self.assertEqual(self.problems(text, "docs/legacy.md"), [])
        self.assertEqual(self.problems(text), [
            "README.md:2 Node.js 22 与 ci.yml 使用的 24 不同",
            "README.md:3 --python 3.12 与 ci.yml 使用的 3.11 不同",
        ])

    def test_cli_scope_and_exit_codes(self):
        self.write("README.md", "`bun run dev:demo`")
        self.write("docs/test.md", "[坏链接](missing.md)")
        self.write("docs/testing/index.md")
        self.write("docs/quality/documentation/README.md")
        self.write("tools/docs_quality/README.md")
        self.write("frontend/node_modules/example/README.md", "[忽略](missing.md)")
        output = io.StringIO()
        with patch.object(check, "ROOT", self.root), redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(check.main([]), 1)
            self.assertIn("检查了 5 份文档，发现 1 处问题", output.getvalue())
            self.assertEqual(check.main(["README.md"]), 0)
            with self.assertRaises(SystemExit) as error:
                check.main(["package.json"])
            self.assertEqual(error.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
