# 奶蛙档案馆 · Naiwa Archive

奶蛙档案馆是一个适合手机浏览的表情包图库。你可以按关键词找奶蛙，翻看合集和排行榜，或把原图保存到设备上。

## 选择启动模式

在项目根目录按需运行其中一条命令。第一次使用请先[安装依赖](#安装依赖)。

| 我想做什么 | 启动命令 | 数据怎么保存 |
| --- | --- | --- |
| 浏览自己收录的图片，保留账号和点赞 | `bun run dev`（默认） | 使用真实图库，需先[配置 PostgreSQL](#搭建自己的图库)。修改会永久保存 |
| 快速体验网站、调试页面，或还没安装 PostgreSQL | `bun run dev:demo` | 使用自带 40 张图片的临时图库。重启后还原，不影响真实图库 |

等终端显示 **PostgreSQL 已就绪** 或 **示例图库 已就绪**，打开[探索页](http://127.0.0.1:5173/explore)。登录时统一使用 `127.0.0.1`，因为它和 `localhost` 不共享登录状态。

**切换模式**时，在启动服务的终端按 `Ctrl+C`，再运行另一条命令并刷新页面。两种模式共用网站端口 `5173` 和 API 端口 `8000`，登录状态各自独立。真实图库连接失败时会停止启动，不会自动切换到示例图库。

## 安装依赖

安装 [Node.js 24](https://nodejs.org/)、[Bun 1.4 或更高版本](https://bun.sh/) 和 [uv](https://docs.astral.sh/uv/)。在项目根目录打开终端，这里能看到 `frontend/`、`backend/` 和 `dev.mjs`。

刚克隆项目时，先安装前端依赖。已经装过的工作区跳过这一步。

```sh
cd frontend
npm ci
cd ..
```

如果 Windows 和 Linux 共用同一份代码，别在共享的 `frontend/node_modules` 上运行 `npm ci` 或 `npm install`，否则可能清掉另一套系统的原生依赖。恢复时，可在两个系统上分别把同一版 `frontend/package.json` 和 `frontend/package-lock.json` 复制到各自的临时目录，在那里运行 `npm ci`。先复制 Windows 的 `node_modules`，保留 `.bin` 里的启动脚本，再从 Linux 的 `node_modules` 补齐 `@esbuild` 和 `@rollup` 下对应架构的包。切换系统后先运行 `node frontend/node_modules/vite/bin/vite.js --version`，再启动网站。

启动脚本优先使用根目录 `.venv` 里的 Python。如果没有这个环境，uv 会自动准备 Python 3.11 和后端依赖，首次运行需要联网。安装后回到[选择启动模式](#选择启动模式)。

### 自动启动 Windows 本机图库

如果已有独立的 PostgreSQL 实例，数据目录是项目下的 `storage/pg-local/data`，可在根目录的 `.env.local` 中加入 `NAIWA_PG_AUTOSTART=1`。数据库需使用 Windows 默认安装路径，只监听 `127.0.0.1`，端口与 `NAIWA_DB_PORT` 一致。

重启电脑后直接运行 `bun run dev` 即可。`dev:real` 和 `dev:all` 也会先检查该实例，已运行时直接复用，未运行时等它就绪再启动网站。按 Ctrl+C 后 PostgreSQL 继续运行。启动失败可查看 `storage/pg-local/server.log`。使用系统服务或远程数据库时无需开启此选项。

### 在 WSL 中使用 Windows 的 PostgreSQL

如果 WSL 使用 NAT 网络，Windows 数据库只监听 `127.0.0.1`，可在项目根目录的 `.env.local` 中加一行 `NAIWA_WSL_WINDOWS_DB=1`。确认 WSL 能运行 `node.exe`。开启上述自动启动选项后，在 WSL 中直接运行 `bun run dev` 即可。未开启时先在 Windows 启动数据库。前端和 API 在 Linux 运行。启动脚本通过当前用户专用的临时套接字连接 Windows 的数据库，退出时关闭连接，无需开放数据库端口。如果 WSL 的默认 Node.js 版本过低，可用 `NAIWA_WSL_NODE` 指定 Linux 版 Node.js 24 的绝对路径。

该选项只影响 WSL 中的 `dev`、`dev:real`、`dev:all`、`admin` 和 `db:status`。备份和迁移仍在 Windows 中运行。使用 Linux 本机的 PostgreSQL 时无需设置此项。

注册时，登录用户名也是初始昵称。登录用户名唯一，设置后不能修改。昵称可以重名，改昵称不影响登录。新密码为 6 到 128 个字符，旧密码仍可登录。默认只提供官方头像。如需开放上传，在根目录 `.env` 中设置 `NAIWA_ALLOW_CUSTOM_AVATAR=1` 并重启 API。详见[账号配置与测试](docs/ACCOUNTS.md)。

已有图库从 Phase 3.2 或后续版本升级时，先停止 API 和后台，在项目根目录按顺序执行以下命令。沿用原来的 `.venv`。备份成功后再迁移，确认版本为 `pg_0017` 后重启服务。

```sh
uv pip install --python .venv -r backend/requirements-dev.txt
bun run db:backup
bun run db:migrate
bun run db:status
```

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

下面用示例图库演示。运行 `bun run dev:demo`，打开[奶蛙档案馆首页](http://127.0.0.1:5173/)。

1. 在首页点 **进入档案馆**。到了登录页，点 **先逛逛** 就能浏览全部图片。
2. 在 **探索** 页搜索“海边”。点一下搜到的图片，再点 **详细**。
3. 确认图片名称是“海边双笑奶蛙”，点 **保存原图**。在微信或 QQ 内打开时，长按图片保存。

要给图片点赞，在登录页输入用户 ID `1` 和启动时终端显示的密码。如果已[配置示例账号](docs/ACCOUNTS.md#mock-account)，用自己设置的密码。点图片上的爱心后，就能在个人主页的 **点赞记录** 里找到这张图。

也可以打开[示例后台](http://127.0.0.1:5173/admin/)，在 **图片** 页搜索编号 `NW-000003`，查看这张图的合集和标签。

## 系统架构

下图展示本机运行的**真实图库**。从左上角的 React 前端开始看，沿实线跟踪请求，沿紫色虚线查看返回结果。

[![React 前端通过 Vite 请求 FastAPI。后端从 PostgreSQL 查询记录，从图片目录读取文件。本机后台和批量导入工具把新图写入同一套存储。](docs/diagrams/architecture.svg)](docs/diagrams/architecture.svg)

- **搜索时**，React 前端请求 `/api/v1/memes`，Vite 将请求转给 FastAPI。后端从 PostgreSQL 查出匹配的图片编号和标签。
- **显示图片时**，前端按编号请求图片。后端从 `storage/postgres/` 读取缩略图或原图，返回给浏览器。
- **点赞时**，后端验证登录状态，把谁赞了哪张图记入 PostgreSQL，再把最新赞数返回给前端。
- **收录新图时**，本机后台和批量导入工具共用入库逻辑。程序先查重，再把图片信息写入数据库，把原图和按需生成的缩略图保存到图片目录。

运行 `bun run dev:demo` 时，前端使用同一套接口，后端改用临时 SQLite 数据库和临时图片目录。重启示例图库不会改动真实图库。

## 搭建自己的图库

新建的真实图库是空的，第一张图需要自己导入。已有图库可以运行 `bun run db:status` 核对数据库和图片数量。确认连接正常后，运行 `bun run dev` 启动网站和 API，原来的 `bun run dev:real` 仍然可用。需要同时启动本机后台时用 `bun run dev:all`，只启动后台用 `bun run admin`。

### 升级已有图库

从 Phase 3.2 或后续版本升级时，先停止 API 和后台，在项目根目录按顺序执行以下命令。沿用原来的 `.venv`。备份成功后再迁移，确认版本为 `pg_0017` 后重启服务。

```sh
uv pip install --python .venv -r backend/requirements-dev.txt
bun run db:backup
bun run db:migrate
bun run db:status
```

### 准备 VS Code 任务

如果还没装过[前端依赖](#安装依赖)，先完成安装。用 VS Code 打开项目根目录，在终端创建 Python 环境并安装依赖。已有 Python 3.11 的 `.venv` 时跳过第一行。

```sh
uv venv --python 3.11 .venv
uv pip install --python .venv -r backend/requirements-dev.txt
```

打开 VS Code 命令面板，选择 **Tasks: Run Task**。下文的 `Naiwa:` 任务都从这里启动。

### 导入第一张图

1. 在本机安装并启动 PostgreSQL，默认端口为 `5432`。按 [PostgreSQL 配置指南](docs/POSTGRES.md) 运行 `Naiwa: Setup PostgreSQL`。
2. 运行 `Naiwa: Local Admin`。任务会更新数据库、打包并打开[本机后台](http://127.0.0.1:8765/)。在 **图片** 页上传一张图，或在 **审核** 页处理 `inbox/` 里的图片。后台只供本机使用，别把端口开放到公网。
3. 在项目根目录运行 `bun run dev`。打开[图片列表](http://127.0.0.1:8000/api/v1/memes?limit=2)核对刚导入的图片编号，再到[探索页](http://127.0.0.1:5173/explore)查看图片。

## 启用去水印高清

后台使用本地模型自动识别待审核图片、比对重复图、推荐标签和合集，也能按需去水印和放大。安装说明见[审核时自动识别](docs/ADMIN.md#审核时自动识别)。网站的[智能搜索和联想](docs/SEARCH.md)使用单独的图库索引。后台会执行模型仓库里的 Python 代码，请只使用可信的仓库。

只需要奶蛙检测、修复和搜索时，可安装[轻量模型](docs/ADMIN.md#轻量模型)。这三项用 CPU 运行，无需 PyTorch。下面是完整版的安装步骤。

1. 先[安装 uv](#安装依赖)。在项目根目录运行下面的命令，把模型下载到与本项目同级的目录。已有模型仓库时跳过这条命令。

   ```sh
   git clone --depth 1 https://github.com/JunWeiLi233/naiwa-yolo-model.git ../naiwa-yolo-model
   ```

2. 确认模型仓库里有 `scripts/restore.py` 和 `model/restore.pt`。使用默认目录时无需配置。模型放在其他位置时，在项目根目录的 `.env` 中设置仓库根目录，例如 `NAIWA_YOLO_MODELS=D:/models/naiwa-yolo-model`。修改后重启后台。
3. 在后台的 **审核** 或 **图片** 页打开一张图片，点 **去水印高清**。首次运行时 uv 会联网安装推理依赖。处理完成后，后台会显示原图和修复图，或提示已保留原图。关闭预览不会替换图片。

已有独立的 Python 环境或想批量处理图片，见[后台操作指南](docs/ADMIN.md#去水印高清)。

`bun run admin` 和 `bun run dev:all` 都不会自动启动[跨站采集](docs/DOWNLOAD.md#跨站采集高清图)。在 **审核 → 爬虫 → 跨站采集** 点击 **采集一轮** 才会开始。采集结果只存入候选缓存，不会自动加入待审或发布。

## 按任务查文档

| 我想做什么 | 从哪里开始 |
| --- | --- |
| 从奶蛙 Hub 下载原图 | [批量下载原图](docs/DOWNLOAD.md) |
| 了解前端、后端和数据库如何配合 | [系统架构](#系统架构) |
| 找到启动脚本、源码和图片目录 | [项目目录结构](#项目目录结构) |
| 检查真实图库和备份 | [Storage Integrity Check 和 Backup Verification](docs/ADMIN.md#integrity) · `bun run storage:check` · `bun run backup:verify` |
| 整理图片、管理账号或备份图库 | [后台操作指南](docs/ADMIN.md) · [批量导入图片](docs/IMPORT.md) · [备份与恢复](docs/ADMIN.md#backup) |
| 修改网站或后台页面 | [前端启动、页面路由与测试](frontend/README.md) · [界面设计规范](frontend/design_system.md) |
| 接入搜索、分类和点赞 | [搜索模型](docs/SEARCH.md) · [API 清单](docs/API-QUICKSTART.md) · [API 接入指南](docs/API.md) · [TypeScript 客户端](frontend/naiwa.ts) |
| 调试注册、登录和找回密码 | [账号配置与测试](docs/ACCOUNTS.md) · [账号系统设计计划](docs/PHASE-3.2.md) |
| 查看接口参数和返回值 | [本机 Swagger UI](http://127.0.0.1:8000/docs) · [OpenAPI 规范](docs/openapi.json) · [静态响应样例](docs/mock/) |
| 修改数据库表结构 | [数据库迁移说明](backend/migrations/README.md) |
| 了解项目范围和上线计划 | [产品范围](MVP.md) · [部署方案草案](docs/DEPLOYMENT.md) |

## 用固定样例测试客户端

要复现 API 文档里的 24 张测试图，先确认端口 `8000` 空闲。运行 `bun run dev:mock` 同时启动网站和 Mock API。只需要 API 时，[准备 VS Code 任务](#准备-vs-code-任务)后运行 `Naiwa: API (Mock)`，或在项目根目录用 uv 手动启动同一个服务。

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
├── dev.mjs                   # 按所选模式启动网站和后端
├── .env.example              # 本机环境变量示例
├── .vscode/tasks.json        # VS Code 启动、迁移和测试任务
├── frontend/
│   ├── src/
│   │   ├── App.tsx           # 网站路由
│   │   ├── pages/            # 探索、分类、排行和图片详情等页面
│   │   ├── components/       # 网站共用组件
│   │   ├── features/         # 各页面的组件和交互逻辑
│   │   ├── data/             # 接口请求、账号和图片状态
│   │   ├── styles/           # 网站样式
│   │   └── admin/            # 管理后台的页面、组件和样式
│   ├── public/               # 网站图片和导览视频
│   ├── demo/                 # 示例图库服务和样例数据
│   ├── naiwa.ts              # TypeScript API 客户端
│   ├── tests/                # 前端测试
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
├── inbox/                    # 本机待审核的图片
└── storage/                  # 本机图库文件和备份
```

这里列出常用路径，省略了依赖、缓存和构建产物。刚克隆项目时可能还没有 `inbox/` 和 `storage/postgres/`。真实图库导入的原图和缩略图默认保存在 `storage/postgres/`。
