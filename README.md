# 奶蛙档案馆 · Naiwa Archive

面向简体中文手机用户的奶蛙图库。**Phase 3.3.1 · API v1.2.0** 的 21 个操作默认读取 PostgreSQL 和本地图片。Local Admin Tool、Batch Import CLI 与 API 使用同一个 database 和 `storage/postgres/`。前端也可以运行独立的 Mock API。

[PostgreSQL 与 pgAdmin 4 实操](docs/POSTGRES.md) · [User System 计划](docs/PHASE-3.2.md) · [账号 API 与测试](docs/ACCOUNTS.md) · [API 清单](docs/API-QUICKSTART.md) · [中文 API 接入指南](docs/API.md) · [OpenAPI 3.1](docs/openapi.json) · [TypeScript client](frontend/naiwa.ts) · [Local Admin](docs/ADMIN.md) · [Batch Import](docs/IMPORT.md) · [搜索模型](docs/SEARCH.md) · [MVP](MVP.md) · [部署计划](docs/DEPLOYMENT.md)

## 同时启动前端和后端

先安装 [Bun](https://bun.sh/) 1.4 或更高版本和 [Node.js](https://nodejs.org/) 24，在 `frontend/` 里运行一次 `npm ci`，再在项目根目录运行以下命令。

```sh
bun run dev
```

打开 [首页](http://127.0.0.1:5173/) 或 [Swagger UI](http://127.0.0.1:8000/docs)。按 Ctrl+C 同时结束两个服务。

后端是独立的 Mock API，不需要 PostgreSQL。它的图片是写着编号的测试图。想看奶蛙，就改用示例图库：

```sh
bun run dev:demo
```

那里有 40 张奶蛙，图片详情里还有示例评论。按[本机混合搜索指南](docs/SEARCH.md)生成示例索引后，可以试试输入拼音“haol”或搜索“我要累死了”。正式网站和 `bun run dev` 都没有评论，因为 API 还没有。

- **Python。** 有 `.venv` 就直接使用，创建方法见下一节。没有的话，请先安装 [uv](https://docs.astral.sh/uv/)，首次启动会自动下载 Python 3.11 和后端依赖，保存在项目目录之外。
- **测试账号。** 在根目录 `.env` 里设置 `NAIWA_MOCK_USERNAME` 和 `NAIWA_MOCK_PASSWORD`，启动后可以在 Swagger UI 里用 ID 1 登录，详见[账号配置](docs/ACCOUNTS.md#mock-account)。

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
| `Naiwa: Setup PostgreSQL` | 仅首次配置本机 5432，需已有 PostgreSQL 和 postgres 密码。只用 Mock 可跳过 |
| `Naiwa: Migrate Database` | 创建或升级 PostgreSQL tables。真实 API 和 Local Admin 启动前自动执行 |
| `Naiwa: API (PostgreSQL)` | 默认 API，监听 127.0.0.1:8000，重启后保留图库和点赞 |
| `Naiwa: Local Admin` | 独立的本机管理页面，监听 127.0.0.1:8765。需要 Node.js 24，先在 `frontend/` 里运行一次 `npm ci` |
| `Naiwa: Build Admin` | 打包管理页面。Local Admin 启动前自动执行 |
| `Naiwa: API (Mock)` | 临时 SQLite 和 24 张测试图，重启后恢复初始状态，无需初始化正式图库 |
| `Naiwa: Backup Archive` | 备份 PostgreSQL 和本地媒体并生成校验清单，恢复见 [Admin 指南](docs/ADMIN.md#backup) |
| `Naiwa: Database Status` | 核对 database、schema、版本、图片数量及目录 |
| `Naiwa: Run Tests (PostgreSQL)` | 本地开发库中的独立临时 schema，结束时自动清理 |
| `Naiwa: Run Tests` | 使用临时目录和测试数据运行 pytest |

两个 API task 都使用 8000，任选一个。切换前在对应 Integrated Terminal 按 Ctrl+C。两个模式使用相同的 Cookie 名，切换测试时请用不同的浏览器 profile，避免登录状态被替换。只做静态布局也可直接使用 [docs/mock/](docs/mock/)。

升级到 Phase 3.2 时，先停止旧版 API 和 Admin，完成备份。复用原有的 `.venv`，在项目根目录执行上方对应系统的 `python -m pip install -r backend/requirements-dev.txt` 那一行，补齐账号功能所需的 `argon2-cffi` 等依赖。然后运行 **Naiwa: Migrate Database**，完成后重启 API 和 Admin。只用 Mock 时也要更新依赖。

Local Admin 可以审核和上传新图，一次修改很多张图片，替换原图，管理合集、标签、用户和官方头像，查看用户的点赞动态。详见 [操作指南](docs/ADMIN.md)。

### 验证真实图库

1. 启动 `Naiwa: API (PostgreSQL)`，打开 [图片列表](http://127.0.0.1:8000/api/v1/memes?limit=2)。新图库返回空列表，绝不会自动填入样图。
2. 同时启动 `Naiwa: Local Admin`。在 [本机管理页面](http://127.0.0.1:8765/) 导入图片或修改 name、tag 和 series。重新请求列表、分类或详情即可看到变化，无需重启。
3. 用 [Swagger UI](http://127.0.0.1:8000/docs) 注册并保存数字 ID 和恢复码，点赞同一张图两次，检查 [已点赞列表](http://127.0.0.1:8000/api/v1/me/likes)。保持同一浏览器和 Cookie，重启真实 API 后应仍可看到记录。

前端继续使用 `http://127.0.0.1:8000/api/v1` 或同源代理 `/api/v1`。使用 `credentials: 'include'`。本地联调不要混用 localhost 和 127.0.0.1。新增账号和头像接口，仍未开放公开上传和管理接口。请勿对外转发 Local Admin 端口。

### 数据与升级

首次运行真实图库先按 [PostgreSQL 指南](docs/POSTGRES.md) 设置根目录 `.env`。项目账号为 `naiwa_app`，默认 database 为 `naiwa_archive`。图片目录默认 `storage/postgres/{original,320,640}/`。修改 `NAIWA_STORAGE` 只会更改媒体目录，请同时核对 database。

从 Phase 3.2 升级前，停止 API 和 Local Admin，执行 **Naiwa: Backup Archive**。确认备份成功后执行 **Naiwa: Migrate Database**，在 **Naiwa: Database Status** 确认 `pg_0004`。原图无需重新导入。旧图的 `name` 初始为 `null`。新增 Response 字段见 [Frontend API 清单](docs/API-QUICKSTART.md)。

从 Phase 2 切换时使用全新的空 PostgreSQL database。保留旧 SQLite 和原图，需要时可重新导入。备份需同时保存 PostgreSQL dump 和图片文件。pg_0003 保留历史点赞总数和旧记录，新账号的已点赞为空。旧访客 Cookie 不再用于认证。

## Integrated Terminal 备用命令

以下命令从项目根目录开始。Windows 可将 `../.venv/bin/python` 改为 `../.venv/Scripts/python.exe`。

```sh
cd backend
../.venv/bin/python -m alembic upgrade head
../.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

在另一个 Integrated Terminal 打包并运行本机管理页面：

```sh
cd frontend
npm run build:admin
cd ../backend
../.venv/bin/python -m admin --open
```

使用 Mock API 时先停止 8000 端口的真实 API。在 VS Code 中运行 **Naiwa: API (Mock)**。可在根目录 `.env` 设置仅供 Mock 使用的账号，详见[账号配置与导出](docs/ACCOUNTS.md#mock-account)。也可手动运行以下命令。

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
| `backend/admin/` | 本地标注、入库和 metadata 编辑。页面在 `frontend/src/admin/` |
| `backend/app/api/` | API routes、PostgreSQL transactions 和Session Cookie |
| `backend/app/schemas/` | v1 请求与响应结构 |
| `backend/app/services/` | 搜索、筛选、排序、分页、点赞与媒体处理 |
| `backend/app/models/`、`backend/migrations/` | SQLAlchemy models 和 Alembic migrations |
| `backend/scripts/`、`backend/tests/` | CLI、导出规范、生成样例和测试 |
| `frontend/`、`docs/` | 示例客户端、接入文档与静态样例 |

在 backend 目录运行 `../.venv/bin/python -m pytest -q`。需要更新静态样例时才运行 `../.venv/bin/python -m scripts.export_contract`，该命令只使用临时 Mock 数据并重写 docs 下的样例和规范。前端 smoke test 仅在 Mock API 运行时，从项目根目录用 Node.js 24 执行 `node frontend/smoke.mjs`。本次保留 /api/v1 路径，点赞、取消点赞及已点赞列表新增 401 登录要求，需同步升级 client。
