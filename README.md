# 奶蛙档案馆 · Naiwa Archive

奶蛙档案馆是一个适合手机浏览的表情包图库。你可以按关键词找奶蛙，翻看合集和排行榜，或把原图保存到设备上。

第一次使用，建议先在电脑上启动示例图库。它自带 40 张奶蛙，无需配置 PostgreSQL。重启后，示例图库会恢复原样，新注册的账号和点赞记录也会清空。想长期保存图片和点赞记录，见[搭建自己的图库](#搭建自己的图库)。

## 启动示例图库

安装 [Node.js 24](https://nodejs.org/) 和 [uv](https://docs.astral.sh/uv/)。在项目根目录打开终端，这里能看到 `frontend/`、`backend/` 和 `dev.mjs`。

刚克隆项目时，先安装前端依赖。已经装过的工作区跳过这一步。

```sh
cd frontend
npm ci
cd ..
```

在第一个终端启动示例图库。首次运行时，uv 会联网准备 Python 3.11 和后端依赖。

```sh
uv run --python 3.11 --with-requirements backend/requirements.txt python -m uvicorn library:create_demo_app --factory --app-dir frontend/demo --host 127.0.0.1 --port 8000
```

等终端显示 `Application startup complete`，保持它运行。在项目根目录打开第二个终端，启动网站。

```sh
cd frontend
npm run dev
```

打开[奶蛙档案馆首页](http://127.0.0.1:5173/)。本地访问时统一使用 `127.0.0.1`，因为 `localhost` 和它不共享登录状态。用完后在两个终端分别按 `Ctrl+C`。

也可在根目录用 Bun 1.4 或更新版本启动。`bun run dev` 默认打开示例图库和网站，开启下文的自动启动后会连接真实图库。随时可以用 `bun run dev:demo` 打开示例图库，`bun run dev:mock` 使用固定的 24 张测试图片。三种图库的登录状态相互独立。按[本机混合搜索指南](docs/SEARCH.md)生成示例索引后，可以试试拼音“haol”或搜索“我要累死了”。

配置好 PostgreSQL 后，`bun run dev:real` 启动真实图库和网站，`bun run dev:all` 还会构建并启动本机后台。单独启动后台用 `bun run admin`。

管理员可直接审核和发布原图。需要本机识别或修复预览时再[安装轻量推理环境](docs/ADMIN.md#light)。[人工审核与云端协作](docs/REVIEW_112.md)说明了模型缺失、误报和重试时的处理。

**Windows 本机数据库自动启动（可选）**　如果已在项目的 `storage/pg-local/data` 初始化独立实例，PostgreSQL 安装在 Windows 默认目录中，可在根目录的 `.env.local` 加入 `NAIWA_PG_AUTOSTART=1`。确认 `.env` 中的 `NAIWA_DB_HOST=127.0.0.1` 和 `NAIWA_DB_PORT` 与数据库配置一致，实例只监听该回环地址。系统服务和远程数据库无需开启此项。

开启后，`bun run dev`、`bun run dev:real` 和 `bun run dev:all` 会复用已有实例，或等数据库启动后再打开真实图库。**修改会永久保存。** 按 Ctrl+C 后数据库继续运行。启动失败时查看 `storage/pg-local/` 下的 `startup.log` 和 `server.log`。脚本不会创建数据库或执行迁移。

在 WSL 里共用这份 Windows 图库时，再在 `.env.local` 加入 `NAIWA_WSL_WINDOWS_DB=1`，确认能运行 `node.exe`。前端和 API 在 Linux 运行，通过当前用户的临时套接字连接 Windows 本机数据库，无需开放新端口。可用 `NAIWA_WSL_NODE` 指定 Linux 版 Node.js 24 的绝对路径。备份和迁移请在 Windows 中执行。

注册时，登录用户名也是初始昵称。登录用户名唯一，设置后不能修改。昵称可以重名，改昵称不影响登录。新密码为 6 到 128 个字符，旧密码仍可登录。默认只提供官方头像。如需开放上传，在根目录 `.env` 中设置 `NAIWA_ALLOW_CUSTOM_AVATAR=1` 并重启 API。详见[账号配置与测试](docs/ACCOUNTS.md)。

管理员可将 GIF 和 JPEG、PNG 混合送审。GIF 只做人工审核，列表使用两种静态 PNG，保存原图保留动画和原始字节。升级前请查阅 [GIF 限制、隔离验证和发布顺序](docs/GIF.md)。

已有图库从 Phase 3.2 或后续版本升级时，先停止 API 和后台，在项目根目录按顺序执行以下命令。沿用原来的 `.venv`。备份成功后再迁移，确认版本为 `pg_0020` 后重启服务。

```sh
uv pip install --python .venv -r backend/requirements-dev.txt
bun run db:backup
bun run db:migrate
bun run db:status
```

使用 `bun run db:schema` 只读检查 PostgreSQL 结构和 Alembic Revision。`bun run db:schema:export` 保存快照，`bun run db:schema:compare` 离线比较两份快照，详见 [Schema Audit 指南](docs/SCHEMA_AUDIT.md)。

专用查重模型可以先用 `bun run duplicates:check -- --example` 离线联调。模型配置和复核报告见[查重调用协议](docs/DUPLICATES.md)。人工合并、点赞去重和撤销见 [Meme Merge API](docs/MERGES.md)。

## 启动后看到 401 或 404

**`"GET /api/v1/me HTTP/1.1" 401 Unauthorized`**

网站会查询当前登录的账号。未登录时，接口返回 `401` 和 `AUTH_REQUIRED`，页面会按访客模式显示，可以继续浏览。如果刚登录仍看到这条记录，确认登录和浏览时都用 `127.0.0.1`，没有混用 `localhost`，再检查登录是否已过期。

**`"GET /admin HTTP/1.1" 404 Not Found`**

真实图库的后台是独立服务。访问网站或 API 的 `/admin` 会返回 `404`。

- **真实图库已在运行时**，在项目根目录另开终端，运行 `bun run admin`，等后台就绪后打开 [本机后台（127.0.0.1:8765）](http://127.0.0.1:8765/)。
- **要一起启动网站、API 和本机后台**，运行 `bun run dev:all`。如果网站和 API 已在运行，先在原终端按 `Ctrl+C` 停止它们，以免端口冲突。
- **使用示例图库时**，运行 `bun run dev:demo`，打开 [http://127.0.0.1:5173/admin/](http://127.0.0.1:5173/admin/)，注意末尾的斜杠。这里的修改会在重启后还原。

## 找到并保存第一张奶蛙

1. 在首页点 **进入档案馆**。到了登录页，点 **先逛逛** 就能浏览全部图片。
2. 在 **探索** 页搜索“海边”。点一下搜到的图片，再点 **详细**。
3. 确认图片编号是 `NW-000003`，点 **保存原图**。在微信或 QQ 内打开时，长按图片保存。

要给图片点赞，在登录页输入用户 ID `1` 和启动时终端显示的密码。如果已[配置示例账号](docs/ACCOUNTS.md#mock-account)，用自己设置的密码。点图片上的爱心后，就能在个人主页的 **点赞记录** 里找到这张图。

也可以打开[示例后台](http://127.0.0.1:5173/admin/)，在 **图片** 页搜索编号 `NW-000003`，查看这张图的合集和标签。

## 系统架构

下图展示本机运行的**真实图库**。从左上角的 React 前端开始看，沿实线跟踪请求，沿紫色虚线查看返回结果。

[![React 前端通过 Vite 请求 FastAPI。后端从 PostgreSQL 查询记录，从图片目录读取文件。管理员审核通过后才会写入图库。](docs/diagrams/architecture.svg)](docs/diagrams/architecture.svg)

- **搜索时**，React 前端请求 `/api/v1/memes`，Vite 将请求转给 FastAPI。后端从 PostgreSQL 查出匹配的图片编号和标签。
- **显示图片时**，前端按编号请求图片。后端从 `storage/postgres/` 读取缩略图或原图，返回给浏览器。
- **点赞时**，后端验证登录状态，把谁赞了哪张图记入 PostgreSQL，再把最新赞数返回给前端。
- **收录新图时**，上传窗口和批量脚本只将图片送审。管理员确认通过后，后台才分配编号、保存原图和缩略图并公开展示。

示例图库使用同一套接口，后端改用临时 SQLite 数据库和临时图片目录。重启示例图库不会改动真实图库。

## 搭建自己的图库

新建的真实图库是空的，第一张图需要自己导入。

示例图库、真实图库 API 和 Mock API 都使用端口 `8000`，一次只能启动一个。切换前，先在运行原服务的终端按 `Ctrl+C`。

### 准备 VS Code 任务

如果还没装过[前端依赖](#启动示例图库)，先完成安装。用 VS Code 打开项目根目录，在终端创建 Python 环境并安装依赖。已有 Python 3.11 的 `.venv` 时跳过第一行。

```sh
uv venv --python 3.11 .venv
uv pip install --python .venv -r backend/requirements-dev.txt
```

打开 VS Code 命令面板，选择 **Tasks: Run Task**。下文的 `Naiwa:` 任务都从这里启动。

### 导入第一张图

1. 在本机安装并启动 PostgreSQL，默认端口为 `5432`。按 [PostgreSQL 配置指南](docs/POSTGRES.md) 运行 `Naiwa: Setup PostgreSQL`。
2. 运行 `Naiwa: Local Admin`。任务会更新数据库、打包并打开[本机后台](http://127.0.0.1:8765/)。在 **图片** 页上传一张图并按 **加入待审核**，在 **审核** 页核对后按 **通过**。后台只供本机使用，别把端口开放到公网。
3. 运行 `Naiwa: API (PostgreSQL)`。打开[图片列表](http://127.0.0.1:8000/api/v1/memes?limit=2)，核对刚导入的图片编号。
4. 如果前端仍在运行，刷新[网站](http://127.0.0.1:5173/)即可。否则在另一个终端进入 `frontend/`，运行 `npm run dev` 后再打开网站。

`bun run admin` 和 `bun run dev:all` 都不会自动启动[跨站采集](docs/DOWNLOAD.md#跨站采集高清图)。在 **审核 → 爬虫 → 跨站采集** 点击 **采集一轮** 才会开始。采集结果只存入候选缓存，不会自动加入待审或发布。

## 按任务查文档

| 我想做什么 | 从哪里开始 |
| --- | --- |
| 从奶蛙 Hub 下载原图 | [批量下载原图](docs/DOWNLOAD.md) |
| 了解前端、后端和数据库如何配合 | [系统架构](#系统架构) |
| 找到启动脚本、源码和图片目录 | [项目目录结构](#项目目录结构) |
| 导出原图和标注 | [Migration Package Export](docs/MIGRATION_PACKAGE.md) · `bun run migration:package` |
| 在隔离环境演练迁入、核验与回滚 | [Migration Package Import](docs/MIGRATION_IMPORT.md) · `bun run migration:sandbox` |
| 检查真实图库和备份 | [Storage Integrity Check 和 Backup Verification](docs/ADMIN.md#integrity) · `bun run storage:check` · `bun run backup:verify` |
| 整理图片、管理账号或备份图库 | [后台操作指南](docs/ADMIN.md) · [批量导入图片](docs/IMPORT.md) · [备份与恢复](docs/ADMIN.md#backup) |
| 修改网站或后台页面 | [前端启动、页面路由与构建](frontend/README.md) · [界面设计规范](frontend/design_system.md) |
| 接入搜索、分类和点赞 | [搜索模型](docs/SEARCH.md) · [API 清单](docs/API-QUICKSTART.md) · [API 接入指南](docs/API.md) · [TypeScript 客户端](frontend/naiwa.ts) |
| 调试注册、登录和找回密码 | [账号配置与测试](docs/ACCOUNTS.md) · [账号系统设计计划](docs/PHASE-3.2.md) |
| 查看接口参数和返回值 | [本机 Swagger UI](http://127.0.0.1:8000/docs) · [OpenAPI 规范](docs/openapi.json) · [静态响应样例](docs/mock/) |
| 修改数据库表结构 | [数据库迁移说明](backend/migrations/README.md) |
| 了解项目范围和上线计划 | [产品范围](MVP.md) · [部署方案草案](docs/DEPLOYMENT.md) |

## 用固定样例测试客户端

要复现 API 文档里的 24 张测试图，先确认端口 `8000` 空闲。已安装前端依赖和 [Bun 1.4 或更高版本](https://bun.sh/) 时，在项目根目录运行 `bun run dev:mock` 即可同时启动网站和 Mock API。用完后按 `Ctrl+C` 同时停止两个服务。

如果只需要 Mock API，可以在[准备 VS Code 任务](#准备-vs-code-任务)后运行 `Naiwa: API (Mock)`，也可以在项目根目录用 uv 启动。

```sh
uv run --python 3.11 --with-requirements backend/requirements.txt python -m uvicorn app.mock:create_mock_app --factory --app-dir backend --host 127.0.0.1 --port 8000
```

服务启动后，在另一个终端的项目根目录运行 `node frontend/smoke.mjs`。这项测试依赖 Mock 的固定样例。

## 项目目录结构

网站和管理后台的页面都在 `frontend/src/`。要改后台界面，找 `frontend/src/admin/`。要改图片审核和入库逻辑，找 `backend/admin/`。

```text
naiwa-archive/
├── README.md                 # 本地启动和使用指南
├── MVP.md                    # 产品范围
├── package.json              # 根目录的 Bun 命令
├── dev.mjs                   # 按命令启动示例图库、Mock 或真实图库
├── .env.example              # 本机环境变量示例
├── .vscode/tasks.json        # VS Code 启动、迁移和测试任务
├── frontend/
│   ├── src/
│   │   ├── App.tsx           # 网站路由
│   │   ├── pages/            # 探索、分类、排行等页面
│   │   ├── components/       # 网站共用组件
│   │   ├── features/         # 各页面的组件和交互逻辑
│   │   ├── data/             # 接口请求、账号和图片状态
│   │   ├── styles/           # 网站样式
│   │   └── admin/            # 管理后台的页面、组件和样式
│   ├── public/               # 网站图片和导览视频
│   ├── demo/                 # 示例图库服务和样例数据
│   ├── naiwa.ts              # TypeScript API 客户端
│   └── smoke.mjs             # 使用 Mock API 的客户端冒烟测试
├── backend/
│   ├── app/
│   │   ├── main.py           # 真实图库 API 入口
│   │   ├── mock.py           # Mock API 入口
│   │   ├── api/              # 接口路由
│   │   ├── schemas/          # 请求和响应格式
│   │   ├── models/           # 数据库模型
│   │   └── services/         # 搜索、排序、点赞和图片处理
│   ├── admin/                # 本机管理服务和图库管理逻辑
│   ├── migrations/           # 数据库迁移脚本
│   ├── scripts/              # 数据库配置、批量导入和备份工具
│   └── tests/                # 后端测试
├── docs/                     # 操作指南、接口规范和静态样例
│   └── diagrams/             # 本文和后端指南中的 Archify 图表
├── inbox/                    # 本机待审核的图片
└── storage/                  # 本机图库文件和备份
```

这里列出常用路径，省略了依赖、缓存和构建产物。真实图库导入的原图和缩略图默认保存在 `storage/postgres/`。
