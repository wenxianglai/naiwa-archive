# 离线检查文档

在仓库根目录用 Python 3.11 运行。只用标准库，不联网，也不执行文档中的命令。

```sh
python tools/docs_quality/check.py
python tools/docs_quality/check.py README.md docs/ADMIN.md
python -m unittest discover -s tools/docs_quality
```

第一条检查根目录、`frontend/`、`backend/migrations/`、`docs/` 及其下一级目录的 Markdown，另含 `docs/quality/*/*.md` 和 `tools/*/README.md`。第二条只检查指定文件，仍会读取链接目标的标题。第三条运行检查器测试。

输出按“文件路径:行号”定位。退出码 `0` 表示本次未发现问题，`1` 表示发现差异，`2` 表示输入或项目配置无法读取。文档和配置文件的符号链接须指向仓库内。

| 检查项 | 对照依据与范围 |
| --- | --- |
| 链接和图片 | 检查行内链接的本地路径、Markdown 的 `#` 标题和 `<a id>`、`<a name>`。仓库根路径以 `/` 开头。忽略外链、代码示例中的链接和非 Markdown 文件的片段。 |
| 启动命令 | 检查行内代码与终端代码块。`bun run` 查[根目录脚本](../../package.json)，`npm run` 和 `npm test` 查[前端脚本](../../frontend/package.json)，也识别 `npm --prefix frontend run`。任务名对照 [VS Code 配置](../../.vscode/tasks.json)。 |
| 运行前提 | 检查 `npm ci` 或 `npm ci --prefix frontend` 的锁文件、后端 `requirements*.txt` 和常见脚本入口。识别 `python3 -I -S` 等写法。根 README 中的 Node.js、Python 版本对照 [CI](../../.github/workflows/ci.yml) 的固定数字版本。版本差异需人工确认。 |

检查器按本仓库的写法匹配。引用式链接、复杂标题、切换目录和命令参数需人工复核。通过检查也不能证明本机已安装依赖、命令能启动或文档描述与程序行为一致。
