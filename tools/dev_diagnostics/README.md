# 启动前检查本机环境

适用于[根目录 README](../../README.md) 和 [dev.mjs](../../dev.mjs) 的默认启动方式。在项目根目录用 Python 3.11+ 运行。Windows PowerShell 可把 `python3` 换成 `py -3.11`。保留 `-I -S`，避免加载当前目录的模块、第三方包和 Python 启动脚本。

```sh
python3 -I -S tools/dev_diagnostics/check.py
python3 -I -S tools/dev_diagnostics/check.py --mode mock
python3 -I -S tools/dev_diagnostics/check.py --mode postgres
```

默认 `demo` 核对示例图库的入口和数据文件。`mock` 换成 `backend/app/mock.py` 和 `seed.json`。两者都无需启动 PostgreSQL。`postgres` 另查真实图库入口、本机后台端口、数据库默认端口，以及 PATH 中的 `psql`、`pg_dump` 和 `pg_restore`。

Cloud 环境保留了 8000 端口，即使显示可绑定，也请给[临时预览](../demo_preview/README.md)另选端口。比如 `python3 -I -S tools/dev_diagnostics/check.py --preview-ports 5184 8117` 核对预览入口和 Git，依次检查网站和 API 端口。

`--preview-ports` 的第一个端口供浏览器访问。若填 6000，浏览器会拒绝连接，诊断会提示换用 5184 等端口。第二个端口由 Vite 访问，可以使用空闲的 6000。

## 如何处理结果

| 看到的结果 | 先检查什么 |
| --- | --- |
| Node.js 版本不符 | CI 使用 Node.js 24。当前 Vite 接受 20.19 以上的 20.x 或 22.12 及以上版本。Bun 1.4+ 只用于根目录快捷命令，缺少 Bun 可按 README 分两个终端运行。 |
| 前端缺包或版本不符 | 在根目录执行 `npm ci --prefix frontend`。工具会核对直接依赖的锁定版本和 Vite 入口，不能判断原生扩展能否加载。 |
| `.venv` 缺包 | `dev.mjs` 优先使用项目的虚拟环境。确认它属于当前系统且使用 Python 3.11，再执行 `uv pip install --python .venv -r backend/requirements.txt`。只核对固定版本的发行包目录和元数据文件，包括 `psycopg-binary`。没有该环境时可用 uv，首次启动可能需要下载。 |
| 5173 或 8000 已占用 | 切换图库前先在原终端按 Ctrl+C。Vite 将 API 转给 `127.0.0.1:8000`，单改后端端口会让请求仍然发往原服务。 |
| 5432 或 8765 已占用 | 5432 可能是预期中的数据库，8765 仅供独立后台使用。对照[本机 PostgreSQL 指南](../../docs/POSTGRES.md)检查配置。在 WSL 下结果只反映 Linux 侧，共用 Windows 数据库还需要能找到 `node.exe`。 |

诊断只在仓库外的可信 PATH 工具上运行 `node --version`、`bun --version`、`uv --version`。环境变量中的预加载选项不会传给子进程。脚本包装器、链接到其他位置的依赖清单或自定义工具路径可能无法核对。端口检查只短暂绑定 IPv4 回环地址，随即释放，不监听、不发送请求。结果只代表检查时刻。

工具不加载 `.env`，不读取图库或凭据，不执行项目代码、安装依赖、启动服务或连接数据库。输出省略个人路径和外部命令的原始内容。退出码 `0` 表示没有发现阻塞项，`1` 表示存在「问题」，`2` 表示命令参数有误。「提示」不改变退出码。

测试使用临时依赖清单和系统分配的临时端口。运行 `python3 -I -S -B -m unittest discover -s tools/dev_diagnostics -v`。
