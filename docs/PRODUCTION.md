# 生产部署

公开站由 Cloudflare Worker 转发请求。Railway 上的 API、图片发布器和管理端从 GitHub `main` 构建。独立发布服务检查提交和 CI，打包时增加云端运行脚本。管理端只监听容器内的回环地址，由 Cloudflare Tunnel 和 Access 保护。公开站的 `/admin` 不提供后台。

## 已有环境升级

1. 核对实际发布提交、备份恢复记录和 `SELECT version_num FROM public.alembic_version`。已有专用库先备份、在副本演练迁移，再由迁移账号升级至 `pg_0020`，按下文补齐[后台检查权限](#后台检查权限)，不要重跑初始化、降级或重写版本号。
2. 先为 API 和管理端配置一致的 `AVATAR_API_SERVICE` 与 `AVATAR_BACKUP_KEY`。按[云端运行说明](CLOUD_RUNTIME.md)检查持久卷、头像备份、图库、同步和 Access。保留现有服务的历史发布状态和备份。
3. 迁移、部署脚本和权限变化需人工复核。按[独立发布说明](CLOUD_RELEASE.md)重新生成发布镜像，先执行检查模式。持续发布只从审核后的主分支构建，不加载本机补丁。发布器不执行数据库迁移。
4. 确认源站 `/readyz` 返回 200，未授权直连图库返回 403，公开站图库能读取，未登录访问管理端跳转 Access。登录后核对图库和缩略图。用隔离样例验证图片下架后不可读取。

## 新建独立数据库

下列 SQL 面向专用的空 Supabase 项目。保持 Data API 关闭。在隔离环境先运行[数据库自检](../deploy/database/check_local.py)。本机需有 Docker、`postgres:17` 镜像和后端开发依赖。在 `backend/` 执行以下命令。

```sh
uv run --python 3.11 --with-requirements requirements-dev.txt python ../deploy/database/check_local.py
```

自检仅连接新建容器。它会创建合成数据，验证角色、发布队列、缓存版本、备份恢复和占位 schema 的回滚，再停止并移除容器。

1. 以项目管理员身份运行 [01_roles.sql](../deploy/database/01_roles.sql)。在安全的管理通道为五个角色分别设置随机密码。禁止把密码写入 SQL、Git、镜像或日志。
2. 配置 `NAIWA_DB_HOST`、`NAIWA_DB_PORT`、`NAIWA_DB_NAME`、`NAIWA_DB_USER`、`NAIWA_DB_PASSWORD` 和 TLS。使用会话连接和 `naiwa_migrate`，在 `backend/` 执行 `python -m alembic upgrade head`。迁移账号仅用于维护。
3. 以项目管理员身份运行 [02_operations.sql](../deploy/database/02_operations.sql)，安装 `naiwa_ops.revision`、`naiwa_ops.publish`、缓存失效与媒体入队触发器、RLS 及运行角色授权。再按下文配置[后台检查权限](#后台检查权限)。这套角色与本地开发用的 `backend/sql/` 模板分开使用。
4. 导入核对过的图库并准备私有 R2 对象。已有图片需要重新入队时才运行 [initial_sync.sql](../deploy/database/initial_sync.sql)。先在持有原图的受信环境运行 `python -m scripts.publish_r2 --stage --limit 100`，按批上传，确认桶中原图齐全再启动管理端。空图库会阻止云端后台启动。[monitor.sql](../deploy/database/monitor.sql) 提供只读检查，最后一条需要 pg_stat_statements。

## 后台检查权限

保持 Data API 关闭。项目管理员复核后手动执行 [03_admin_health.sql](../deploy/database/03_admin_health.sql) 和 [05_account_controls.sql](../deploy/database/05_account_controls.sql)，再运行只读的 [verify.sql](../deploy/database/verify.sql)。账号授权允许后台读取限制和头像版本，修改限制，并仅对已封禁账号撤销会话。后台无法读取密码或会话令牌。授权脚本可以重复执行，不修改迁移版本和队列数据。

`naiwa_admin` 可以读取 `public.alembic_version.version_num` 和 `naiwa_ops.publish.queued_at`，用于显示当前版本、待处理数和等待超过 15 分钟的任务数。后台不能直接修改这两张表，也不能读取队列里的图片编号、摘要和暂存状态。部署后登录后台，在“服务器”页核对版本和队列状态。

**已有数据库升级。** 旧版 02 曾直接授予 `naiwa_admin` 删除图片的权限，物理删除会级联清除匿名点赞。请勿在已有库重跑 02。由项目管理员先确认目标、授权来源和外部工具依赖。若仅存在这项旧授权，经单独审批后在维护窗口执行 `REVOKE DELETE ON public.memes FROM naiwa_admin` 并复跑 [verify.sql](../deploy/database/verify.sql)。若仍有继承权限或其他异常授权，请停止并核对来源。后台回收和恢复只需更新图片。收紧删除权限属于长期配置，撤销 04 时保持不变。

图库迁移使用的[旧匿名点赞临时权限](MIGRATION_PREFLIGHT.md#旧匿名点赞的临时权限)需另行审批。常规部署和 Admin Health 无需执行 04 脚本。

## 确认 Admin 部署版本

后台「服务器」页沿用 Health API 的 commit 字段，显示当前 Admin 镜像对应的 Git SHA 前 8 位。Release Service 在校验 main、生成服务内容摘要后写入只读版本文件。只改其他服务时，Admin 可继续显示上次实际构建的版本。平台提供 Git SHA 时需与镜像标记一致。两者冲突或标记异常时隐藏版本，其他健康检查照常运行。

当 Release Service 提示 deployment configuration or migration needs review，先核对上次基线以来的受保护文件和数据库变更。确认两套 main CI 均通过，再从干净的 main 使用 deploy/cloud/prepare.py 和已核验的公共 CA 生成发布目录，单独更新 release 服务。不要手写版本文件或修改已发布的 SHA 来消除告警。新版会记录等待复核的基线（review_anchor）。目标和基线均未变化时暂停重复构建，不消耗失败次数。任一变化后仍须重新通过 CI 和受保护路径检查。真正的构建或发布失败仍以三次为限。若旧版已耗尽同一提交的三次重试，人工确认原因已消除且 pending 仍等于当前 main 后，才可只重置该次重试计数。确认日志出现 release complete 后，复查实际服务版本和后台健康状态。

## 运行配置

- 运行时使用 `NAIWA_PRODUCTION=1`、`NAIWA_DB_SSLMODE=verify-full` 和可信 CA。API 和发布器将 `NAIWA_DB_SSLROOTCERT` 指向镜像中的 `/srv/backend/deploy/prod-ca-2021.crt`，各自使用 `naiwa_api` 和 `naiwa_publisher`。管理、备份进程使用独立角色。
- API 挂载头像卷到 `/data`，使用 `/readyz` 检查。发布器构建参数设为 `INSTALL_PUBLISHER=1`，按独立的定时配置处理预览。发布器需要 `R2_ACCOUNT_ID`、`R2_BUCKET`、`R2_ACCESS_KEY_ID`、`R2_SECRET_ACCESS_KEY`。凭据只授予所需的桶权限。
- Worker 需要 `RAILWAY_ORIGIN`、`TURNSTILE_SECRET` 和 `ORIGIN_SECRET`。后者与 API 的 `NAIWA_ORIGIN_SECRET` 一致。前端构建使用配套的公开 `VITE_TURNSTILE_SITE_KEY`。Cloudflare 控制台的统计脚本由平台注入，前端无需重复添加。
- 云端 Restic 快照与[本机 Full Restore](MIGRATION.md)的格式不同。云端恢复先在隔离 PostgreSQL 17 中核对导出、角色、表计数和媒体摘要，再单独复核运行授权。不要直接覆盖线上数据。

## Data API 已关闭时的就绪检查

仅当日志反复出现缺失 `pg_pgrst_no_exposed_schemas` 的 3F000 并伴随就绪检查 503 时，按 [Supabase 说明](https://supabase.com/kb/troubleshooting/schema-pg_pgrst_no_exposed_schemas-does-not-exist) 核对角色设置。确认未自定义暴露范围后，管理员可手动运行[修复脚本](../deploy/database/supabase-disabled-api.sql)。它让 PostgREST 指向一个无访问权限的空 schema，保持 Data API 关闭。复查缓存加载为零个关系和 RPC、就绪探针返回 200，观察数据库日志。如需撤销，先核对角色和空 schema，再用[回滚脚本](../deploy/database/supabase-disabled-api-rollback.sql)。两个脚本均不随发布自动运行。
