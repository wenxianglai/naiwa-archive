# 奶蛙档案馆 · Naiwa Archive

面向简体中文手机用户的奶蛙图库。**Phase 3.3.1 · API v1.2.0** 的 20 个操作默认读取 PostgreSQL 和本地图片。Local Admin Tool、Batch Import CLI 与 API 使用同一个 database 和 `storage/postgres/`。前端也可以运行独立的 Mock API。

[PostgreSQL 与 pgAdmin 4 实操](docs/POSTGRES.md) · [User System 计划](docs/PHASE-3.2.md) · [账号 API 与测试](docs/ACCOUNTS.md) · [API 清单](docs/API-QUICKSTART.md) · [中文 API 接入指南](docs/API.md) · [OpenAPI 3.1](docs/openapi.json) · [TypeScript client](frontend/naiwa.ts) · [Local Admin](docs/ADMIN.md) · [Batch Import](docs/IMPORT.md) · [MVP](MVP.md) · [部署计划](docs/DEPLOYMENT.md)

## 用 Bun 启动本地开发环境

在 VS Code 打开项目根目录。先安装 [Bun](https://bun.sh/) 1.4+、Node.js 24 和下节的 Python 环境。首次安装 Frontend 依赖，或 frontend/package-lock.json 变更后，在根目录执行 `npm ci --prefix frontend`。没有 .venv 时，启动脚本会尝试用已安装的 [uv](https://docs.astral.sh/uv/) 准备 Python 3.11 和依赖。

### 选择启动模式

在项目根目录按需运行其中一条命令。

| 我想做什么 | 启动命令 | 数据怎么保存 |
| --- | --- | --- |
| 浏览自己收录的图片，保留账号和点赞 | `bun run dev`（默认） | 使用真实图库，需先[配置并启动 PostgreSQL](#首次配置和升级)。修改会永久保存 |
| 快速体验网站、调试页面，或还没安装 PostgreSQL | `bun run dev:demo` | 使用自带 40 张图片的临时图库。重启后还原，不影响真实图库 |

等终端显示 **PostgreSQL 已就绪** 或 **示例图库 已就绪**，打开[探索页](http://127.0.0.1:5173/explore)或 [Swagger UI](http://127.0.0.1:8000/docs)。新建的真实图库是空的，需要先[导入图片](docs/IMPORT.md)。如果连接数据库失败，启动脚本会退出，不会自动切换图库。

**切换模式**时，先关闭旧页面，在启动服务的终端按 `Ctrl+C`，再运行另一条命令并重新打开网站。两种模式共用网站端口 `5173` 和 API 端口 `8000`。停止网站后 PostgreSQL 仍会运行。

### 其他命令

需要同时打开[本机管理后台](http://127.0.0.1:8765/)时，运行 `bun run dev:all`，或在 VS Code 的 **Tasks: Run Task** 中选择 **Naiwa: Dev All (PostgreSQL)**。

| 根目录命令 | 启动服务或执行操作 |
|---|---|
| `bun run dev:real` | 等同于 `bun run dev`，启动网站和真实图库 |
| `bun run dev:mock` | 启动网站和 Mock API，使用固定的 24 张测试图，供客户端冒烟测试使用 |
| `bun run dev:all` | Vite 5173 + PostgreSQL API 8000 + Local Admin 8765 |
| `bun run admin` | 单独启动真实图库 Local Admin 8765 |
| `bun run test` | 临时 SQLite 环境的 Backend tests 和 Frontend TypeScript typecheck |
| `bun run db:status` | 查看真实数据库连接、媒体目录、当前 revision 和在库数量 |
| `bun run db:backup` | 备份真实数据库和媒体，校验文件，结果保存在 Git 忽略的 storage/backups/ |
| `bun run db:migrate` | 对 .env 指向的 PostgreSQL 执行 Alembic upgrade head |

### 首次配置和升级

- **新数据库**先完成 [PostgreSQL 配置](docs/POSTGRES.md)，再执行 `bun run db:migrate` 和 `bun run db:status`。
- **已有图库**升级前先停止网站与 Admin，执行 `bun run db:backup`，确认校验通过，再执行 `bun run db:migrate` 和 `bun run db:status`。Phase 3.3.1 对应 pg_0004。Bun 启动真实服务时只检查 schema，数据库连接或检查失败会退出，不会切到 Mock。
- **登录状态**和前端缓存按真实图库、示例图库、Mock 分开保存。测试账号可按[账号配置](docs/ACCOUNTS.md#mock-account)设置。
- **端口被占用**时检查 VS Code 的 Tasks: Show Running Tasks。先在对应 Terminal 按 Control + C，或用 Tasks: Terminate Task 结束旧任务。同一端口无需再启动第二份服务。
- **可选联调检查**适用于 macOS / Linux。准备好真实数据库，关闭本地服务后运行 `.venv/bin/python scripts/check_dev.py`。脚本逐个启动和关闭各模式，只读验证图片、Vite 代理、端口冲突和数据库不可用时的退出行为。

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
| `Naiwa: Local Admin` | 独立的本机管理页面，监听 127.0.0.1:8765 |
| `Naiwa: API (Mock)` | 临时 SQLite 和 24 张测试图，重启后恢复初始状态，无需初始化正式图库 |
| `Naiwa: Backup Archive` | 备份 PostgreSQL 和本地媒体并生成校验清单，恢复见 [Admin 指南](docs/ADMIN.md#backup) |
| `Naiwa: Database Status` | 核对 database、schema、版本、图片数量及目录 |
| `Naiwa: Run Tests (PostgreSQL)` | 本地开发库中的独立临时 schema，结束时自动清理 |
| `Naiwa: Run Tests` | 使用临时目录和测试数据运行 pytest |

两个 API task 都使用 8000，任选一个。切换前在对应 Integrated Terminal 按 Ctrl+C。两个模式使用相同的 Cookie 名，切换测试时请用不同的浏览器 profile，避免登录状态被替换。只做静态布局也可直接使用 [docs/mock/](docs/mock/)。

升级到 Phase 3.2 时停止旧版 API 和 Admin，备份后运行 migration，再重新启动两个 Tasks。新版 Local Admin 的「批量整理」支持多选、分类管理、回收站、替换图片和官方头像。详见 [操作指南](docs/ADMIN.md)。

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

在另一个 Integrated Terminal 运行本机管理页面：

```sh
cd backend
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
| `backend/admin/` | 本地标注、入库和 metadata 编辑 |
| `backend/app/api/` | API routes、PostgreSQL transactions 和Session Cookie |
| `backend/app/schemas/` | v1 请求与响应结构 |
| `backend/app/services/` | 搜索、筛选、排序、分页、点赞与媒体处理 |
| `backend/app/models/`、`backend/migrations/` | SQLAlchemy models 和 Alembic migrations |
| `backend/scripts/`、`backend/tests/` | CLI、导出规范、生成样例和测试 |
| `frontend/`、`docs/` | 示例客户端、接入文档与静态样例 |

在 backend 目录运行 `../.venv/bin/python -m pytest -q`。需要更新静态样例时才运行 `../.venv/bin/python -m scripts.export_contract`，该命令只使用临时 Mock 数据并重写 docs 下的样例和规范。前端 smoke test 仅在 Mock API 运行时，从项目根目录用 Node.js 24 执行 `node frontend/smoke.mjs`。本次保留 /api/v1 路径，点赞、取消点赞及已点赞列表新增 401 登录要求，需同步升级 client。
