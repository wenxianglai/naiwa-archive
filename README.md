# 奶蛙档案馆 · Naiwa Archive

面向简体中文手机用户的奶蛙图库。**Phase 2 · API v1.0.0** 的 9 个操作默认读取 SQLite 和本地图片。Local Admin Tool、Batch Import CLI 与 API 使用同一个 `storage/`。前端也可以运行独立的 Mock API。

[中文 API 接入指南](docs/API.md) · [OpenAPI 3.1](docs/openapi.json) · [TypeScript client](frontend/naiwa.ts) · [Local Admin](docs/ADMIN.md) · [Batch Import](docs/IMPORT.md) · [MVP](MVP.md)

## 在 VS Code 启动

用 File → Open Folder 打开含有 `.vscode` 和 `backend` 的项目根目录。首次 clone 时先用 Terminal → New Terminal 安装 Python 3.11 环境。已安装依赖可直接开始下一步。

**macOS / Linux**

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements-dev.txt
```

**Windows PowerShell**

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt
```

用 `⇧⌘P`（Windows / Linux 用 `Ctrl+Shift+P`）打开 Command Palette，执行 **Tasks: Run Task**。

| Task | 何时用 |
| --- | --- |
| `Naiwa: Migrate Database` | 首次初始化或升级 SQLite。运行真实 API 也会先自动执行该 task |
| `Naiwa: API (SQLite)` | 默认 API，监听 127.0.0.1:8000，重启后保留图库和点赞 |
| `Naiwa: Local Admin` | 独立的本机管理页面，监听 127.0.0.1:8765 |
| `Naiwa: API (Mock)` | 临时 SQLite 和 24 张测试图，重启后恢复初始状态，无需初始化正式图库 |
| `Naiwa: Run Tests` | 使用临时目录和测试数据运行 pytest |

两个 API task 都使用 8000，任选一个。切换前在对应 Integrated Terminal 按 Ctrl+C。两个模式使用相同的 Cookie 名，切换测试时请用不同的浏览器 profile，避免访客身份被替换。只做静态布局也可直接使用 [docs/mock/](docs/mock/)。

### 验证真实图库

1. 启动 `Naiwa: API (SQLite)`，打开 [图片列表](http://127.0.0.1:8000/api/v1/memes?limit=2)。新图库返回空列表，绝不会自动填入样图。
2. 同时启动 `Naiwa: Local Admin`。在 [本机管理页面](http://127.0.0.1:8765/) 导入图片或修改 tag 和 series。重新请求列表、分类或详情即可看到变化，无需重启。
3. 用 [Swagger UI](http://127.0.0.1:8000/docs) 点赞同一张图两次，检查 [已点赞列表](http://127.0.0.1:8000/api/v1/me/likes)。保持同一浏览器和 Cookie，重启真实 API 后应仍可看到记录。

前端继续使用 `http://127.0.0.1:8000/api/v1` 或同源代理 `/api/v1`。使用 `credentials: 'include'`。本地联调不要混用 localhost 和 127.0.0.1。未增加公网 upload、管理或登录接口。请勿对外转发 Local Admin 端口。

### 数据与升级

默认 database 为 `storage/archive.sqlite3`。原图和预览分别在 `storage/original/`、`storage/320/`、`storage/640/`。可为所有进程设置同一绝对路径 `NAIWA_STORAGE`。使用自定义路径时，请让 VS Code 继承该环境变量，或在同一环境下手动启动各服务。

从 Phase 1 升级前建议先停止写入并备份整个 storage。Alembic revision `0002_visitor_likes` 新增 `visitors` 和 `visitor_likes`，保留原来的图片、ID 和已有计数。旧计数没有对应的访客关系。匿名身份依赖浏览器的 HttpOnly Cookie，清除 Cookie 或更换设备后无法找回原列表。图像及 database 不进入 Git。

## Integrated Terminal 备用命令

以下命令从项目根目录开始。Windows 可将 `../.venv/bin/python` 改为 `../.venv/Scripts/python.exe`。

```sh
cd backend
../.venv/bin/python -m alembic upgrade head
../.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

在另一个 Integrated Terminal 运行本机管理页面：

```sh
cd backend
../.venv/bin/python -m admin --open
```

使用 Mock API 时停止真实 API，然后运行：

```sh
cd backend
../.venv/bin/python -m uvicorn app.mock:create_mock_app --factory --host 127.0.0.1 --port 8000
```

原有 Dockerfile 也可启动独立 Mock，未挂载本机正式图库。

```sh
docker build -t naiwa-mock ./backend
docker run --rm -p 127.0.0.1:8000:8000 naiwa-mock
```

## 协作与测试

| 路径 | 内容 |
| --- | --- |
| `backend/admin/` | 本地标注、入库和 metadata 编辑 |
| `backend/app/api/` | API routes、SQLite transactions 和匿名 Cookie |
| `backend/app/schemas/` | v1 请求与响应结构 |
| `backend/app/services/` | 搜索、筛选、排序、分页、点赞与媒体处理 |
| `backend/app/models/`、`backend/migrations/` | SQLAlchemy models 和 Alembic migrations |
| `backend/scripts/`、`backend/tests/` | CLI、导出规范、生成样例和测试 |
| `frontend/`、`docs/` | 示例客户端、接入文档与静态样例 |

在 backend 目录运行 `../.venv/bin/python -m pytest -q`。需要更新静态样例时才运行 `../.venv/bin/python -m scripts.export_contract`，该命令只使用临时 Mock 数据并重写 docs 下的样例和规范。前端 smoke test 仅在 Mock API 运行时，从项目根目录用 Node.js 24 执行 `node frontend/smoke.mjs`。不兼容的 API 变更需使用新版本路径。
