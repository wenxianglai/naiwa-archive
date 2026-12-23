# 奶蛙档案馆 · Naiwa Archive

面向简体中文手机用户的奶蛙图库。**Phase 1.5 · API v1.0.0** 已支持本地 SQLite、图片存储和 batch import。见 [入库指南](docs/IMPORT.md)。前端联调继续使用独立的 Phase 0 Mock API，未接入正式图库或用户投稿。

**本地图库管理**　用 VS Code 打开项目根目录，执行 `Tasks: Run Task → Naiwa: Local Admin`。详见 [Local Admin Tool 使用指南](docs/ADMIN.md)。

**前端伙伴从 [中文 API 接入指南](docs/API.md) 开始。** 另附 [OpenAPI 3.1](docs/openapi.json)、[TypeScript 示例客户端](frontend/naiwa.ts) 和 [首版需求](MVP.md)。

## 直接使用 Mock 数据

无需安装 Python。将 [docs/mock/](docs/mock/) 复制到前端项目的静态资源目录。先读取 `/mock/page-1.json` 和 `/mock/page-2.json`，或从 `/mock/all.json` 读取 24 条样例。配套的编号测试图在 `/mock/images/`。筛选、点赞前后和各种错误都有独立 JSON 快照。

## 运行本地 API

需要交互时，在项目根目录使用 Python 3.11。以下两种启动方式任选一种。服务只用于本地开发，使用单进程。关闭或重启会重置所有访客和点赞。

**macOS / Linux**

```sh
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

**Windows PowerShell**

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

已有环境可直接执行对应的最后一行。也可以用 Docker 代替本机 Python。

```sh
docker build -t naiwa-mock ./backend
docker run --rm -p 127.0.0.1:8000:8000 naiwa-mock
```

- [首屏数据](http://127.0.0.1:8000/api/v1/memes?limit=2) 应返回 #24 和 #23。
- [Swagger UI](http://127.0.0.1:8000/docs) 可交互试用，页面资源加载受限时可直接读取 [本地规范文件](docs/openapi.json)。
- 前端请求基址为 `http://127.0.0.1:8000/api/v1`。浏览器前后端统一使用 `127.0.0.1`，也可用同源开发代理并保留 `/api/v1`。不要混用 localhost 和 IP。
- 结束服务按 Ctrl+C。当前不提供公网服务。

## 协作与验证

后端用 FastAPI 和 Pydantic 定义接口，Pillow 提供测试图。本地 batch import 使用 SQLite、SQLAlchemy 和 Alembic。前端独立选框架，通过 HTTP 联调。

| 路径 | 内容 |
| --- | --- |
| `backend/admin/` | 本机标注、batch import 和馆藏 metadata 编辑 |
| `backend/app/api/` | 9 个 HTTP 操作和匿名 Cookie |
| `backend/app/schemas/` | v1 数据类型和验证规则 |
| `backend/app/services/` | 内存数据、筛选、游标、图片测试样例 |
| `backend/app/models/`、`backend/migrations/` | SQLAlchemy models 和 Alembic migrations |
| `backend/scripts/`、`backend/tests/` | 导出规范、生成样例和测试 |
| `frontend/` | 示例客户端与端到端测试，未引入 UI 框架 |
| `docs/` | 接入指南、OpenAPI、静态样例 |
| `storage/{original,320,640}/` | 正式图库目录，实际图片不进入 Git |

在已激活的 Python 3.11 虚拟环境中，从项目根目录运行以下命令。无需先启动服务。

```sh
python -m pip install -r backend/requirements-dev.txt
cd backend
python -m pytest -q
```

变更契约或种子后，在 `backend/` 下执行 `python -m scripts.export_contract`，更新指南、客户端及测试，再运行测试。导出命令会重写 `docs/openapi.json` 和配套样例。不要把真实图片放入 `docs/mock/`。对现有前端不兼容的字段或语义变更使用新版本路径。

本地 API 启动后，还可在另一终端的项目根目录用 Node.js 24 运行 `node frontend/smoke.mjs`，不依赖 npm 包。脚本模拟浏览器 Cookie，只针对运行在本机 8000 端口的 Phase 0 Mock。
