# 文档索引与勘误

按 `9e52e40` 的 25 份 Markdown 和对应源码核对。[离线检查器](../../../tools/docs_quality/README.md)核对了链接、任务名和命令。下列勘误来自人工比对，行号对应这个版本。

## 按任务选入口

| 任务 | 先读 | 需要细节时 |
| --- | --- | --- |
| 试用、改页面 | [启动示例图库](../../../README.md#启动示例图库) | [前端构建与路由](../../../frontend/README.md) · [设计规范](../../../frontend/design_system.md) · [探索页排布](../../EXPLORE-LAYOUT.md) |
| 接入网站 API | [接入指南](../../API.md) · [快速清单](../../API-QUICKSTART.md) | [搜索](../../SEARCH.md#search-core) · [账号](../../ACCOUNTS.md) · [安全与限流](../../SECURITY.md) |
| 收图与审核 | [后台操作](../../ADMIN.md) | [下载](../../DOWNLOAD.md) · [批量导入](../../IMPORT.md) · [查重](../../DUPLICATES.md) · [人工合并与撤销](../../MERGES.md) |
| 维护本机图库 | [PostgreSQL 配置](../../POSTGRES.md) | [表结构迁移](../../../backend/migrations/README.md) · [备份检查](../../ADMIN.md#integrity) · [隔离恢复](../../MIGRATION.md#restore) |
| 比较或迁入图库 | [比较两份目录清单](../../MIGRATION.md) | [导出 ZIP](../../MIGRATION_PACKAGE.md) · [在独立库演练迁入](../../MIGRATION_IMPORT.md) |
| 查生产配置 | [生产部署](../../PRODUCTION.md) | [发布服务](../../CLOUD_RELEASE.md) · [云端运行与备份](../../CLOUD_RUNTIME.md) |

**历史材料**　[首版范围](../../../MVP.md)、[账号系统开发计划](../../PHASE-3.2.md)和[部署草案](../../DEPLOYMENT.md)记录当时的设计。查现行接口、配置或操作步骤时，优先看上表。

## 建议修订

**先修正试用命令。** [前端启动说明](../../../frontend/README.md#启动与构建)第 12 行把 `bun run dev` 等同于 `bun run dev:demo`。Windows 或 WSL 满足[本机数据库自动启动条件](../../../scripts/start-postgres.mjs)时，[启动器](../../../dev.mjs)会将 `dev` 切换到 `dev:real`，操作会持久保存。建议把试用命令改为 `bun run dev:demo`，另列 `dev` 的切换条件。

使用两个终端时，[根目录 README](../../../README.md#启动示例图库)第 29 行的 `npm run dev` 可以显示示例图片。要同时看到[示例评论](../../../frontend/src/data/samples.ts)，请按[前端说明](../../../frontend/README.md#启动与构建)第 44 行改用 `npm run dev -- --mode demo`。

**后台启动前提。** [后台指南](../../ADMIN.md#1-启动与停止)第 13 行说手动命令和 VS Code 任务效果相同。[任务配置](../../../.vscode/tasks.json)会先执行数据库迁移和后台构建，手动示例只有构建和启动。[后台启动检查](../../../backend/admin/server.py)遇到缺表或缺列会报错。建议在示例前注明须已完成[建表或升级](../../POSTGRES.md#2-vs-code-启动顺序)。

**账号测试缺少 pip。** [账号测试](../../ACCOUNTS.md#vs-code-本机测试)第 104 行要求 `.venv/bin/python -m pip`。[根目录的准备步骤](../../../README.md#准备-vs-code-任务)使用 `uv venv`，默认不在环境内安装 pip。建议直接链接这一步，沿用 `uv pip install --python .venv -r backend/requirements-dev.txt`。

**用编号登录。** [快速清单](../../API-QUICKSTART.md)第 15 行的 `id` 容易被当作请求字段。第 44、47 行的表格和[请求模型](../../../backend/app/schemas/accounts.py)用的是 `user_id`。建议写成“登录或重置密码时，传 `login_name`，或把资料中的 `data.id` 作为 `user_id` 传入。二选一。”

**分类接口漏列。** [接入指南](../../API.md)第 5 行和[快速清单](../../API-QUICKSTART.md)第 20 行都写了 24 个操作。将 [OpenAPI](../../openapi.json) 的 `paths` 去掉 `/api/v1` 前缀，按 HTTP 方法和路径与清单两张表逐行比对，唯一漏项是 [GET /categories](../../API.md#get-categories)。[路由](../../../backend/app/api/routes.py)和[客户端](../../../frontend/naiwa.ts)都已支持。建议补上该行，两处总数改为 25（图库 11、账号和头像 14）。Mock 的 24 张图片无需改动。

**迁移范围。** [目录比较指南](../../MIGRATION.md)第 3 行说“当前没有执行迁移的命令”。建议改为“这两个命令只生成清单和比较报告”，再链接[演练库写入步骤](../../MIGRATION_IMPORT.md#4-确认并写入演练库)，避免把清单预览与 ZIP 迁入混在一起。
