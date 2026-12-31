# Phase 5.0C4.1 · Production Migration Preflight

用这个命令核对目标环境和候选 ZIP。它只输出 JSON。PostgreSQL 使用 `REPEATABLE READ, READ ONLY` 事务，不调用 `nextval`，不执行 DDL、授权、导入或 Rollback。文件系统只读。云端模式只读取已有的 R2 对象。CLI 要求显式选择一个目标。

## 在 VS Code 用独立 PostgreSQL 演练

在仓库根目录打开两个 Terminal。在第一个 Terminal 执行 `bun run migration:sandbox`，将输出的 `work='...'` 一行复制到第二个 Terminal 执行。保留第一个 Terminal。

在第二个 Terminal 里把路径改为 [C1 导出](MIGRATION_PACKAGE.md) 的本地 ZIP。

```sh
file='storage/migrations/你的迁移包.zip'
bun run migration:preflight -- "$file" --sandbox "$work"
```

先用空库跑一遍。需要测试增量时，按 [C2 演练](MIGRATION_IMPORT.md) 的步骤在同一 sandbox 中导入一个小包，再对全量包重新执行 Preflight。观察 `projection.counts`、`identity.maxId` 和 `identity.sequenceLast`。重复检查不会消耗 ID。结束后在第一个 Terminal 按 Enter 停止实例。

省略 ZIP 可以只盘点环境，此时 `package` 为 WARNING。sandbox 模式跳过线上角色、发布队列、R2 和 Cloud Backup 检查。sandbox 通过只代表本机演练结果。

## 如何读报告

| 状态 | Exit code | 下一步 |
| --- | --- | --- |
| PASS | 0 | 所选范围的检查通过，保留报告供人工核对 |
| WARNING | 1 | 有需人工处理的冲突、队列积压或缺少 ZIP |
| BLOCKED | 2 | 停止迁移。核对失败项，修复后重新检查 |

- `target` 表示目标选择和连接配置检查。遇到缺少权限、配置、损坏 ZIP 或未完成的查询时，`incomplete` 会阻止通过。报告省略连接串、凭据、图片名称、用户及完整异常文本。
- `revision`、`schema_objects` 和 `identity` 检查 pg_0019、Identity、可用的排行索引、原图摘要唯一约束、关联 Sequence 和当前最大 ID。Sequence 不保证连续。上线前另做完整 Schema Audit。
- `storage` 估算新增空间，含 ZIP 的两倍大小和可能需要的预览像素空间。它不预留空间，也不覆盖完整数据库备份。检查 Storage 和 Inbox 路径及当前图库原图的大小、SHA-256 和已知历史。正式执行前仍需暂停图库写入并复核容量。
- `projection` 复用 C2 的 SHA-256 比对逻辑，输出各类候选数量和预计新增的 Tag、Series 数量。存在冲突或需复核的记录时请逐条核对。聚合数字不授权写入。
- `permission_legacy_likes` 保护旧匿名点赞路径。只允许读取 `visitor_likes.meme_id`。权限缺失、RLS 可能隐藏记录或授权范围过大时停止迁移。见下方维护步骤。
- `publish_queue` 仅用现有列权限读入队时间。非空队列提示 WARNING，超过 15 分钟的积压提示 BLOCKED。空队列不能证明 Publisher 正在运行。另核对 Railway 的最近一次任务结果。
- `r2_sample` 选取一张长边最大的可见图片，读取原图验证摘要，并对不同的预览 key 执行 HEAD。抽样不能证明所有对象可用或具备写入权限。

## 旧匿名点赞的临时权限

C3 通过 `EXISTS (SELECT meme_id FROM public.visitor_likes WHERE meme_id = ...)` 检查旧互动。即使图片的点赞数为零，也必须能看见对应记录。只读 Preflight 不尝试修复权限，也不把查不到的记录视作零。现有 Sandbox 流程不依赖以下授权。

1. 先保持当前授权执行 Preflight，核对 `pg_0019`、表所有者、RLS、现有 grants 和 policies。确认数据库为预期的独立项目并已配置 Admin Health。
2. 仅在获得单独批准后，由项目管理员在维护窗口手动执行 [04_migration_likes.sql](../deploy/database/04_migration_likes.sql)。脚本创建只面向 `naiwa_admin` 的 SELECT policy 和单列授权。该角色可读所有旧点赞关联的图片 ID，因此可以统计每张图片的旧点赞次数。它不能读取访客标识或更改这些记录。脚本拒绝覆盖既有授权，不可重复执行。它不会随 Alembic、发布或 Preflight 自动运行。
3. 重新运行只读 Preflight。确认其他检查也通过，并在实际写入前独立审批。任何 RESTRICTIVE SELECT 或 ALL policy 都会保守地阻止此检查通过，需要人工确认。不要禁用 RLS 或使用高权限角色执行迁移。
4. 验证和 Rollback 窗口结束后，由管理员复核并手动执行 [04_migration_likes_rollback.sql](../deploy/database/04_migration_likes_rollback.sql)，仅撤销本次权限。恢复后 `permission_legacy_likes` 应再次显示 BLOCKED。此脚本不会撤销导入的图片或修改点赞记录。

在本地用 `deploy/database/check_local.py` 检查授权和撤销、可见性、越权拒绝与 Restore。对已部署服务，如果当前只能读取 PostgreSQL、平台日志或公开图片，请单独记录核对范围。日志中的进程退出码、缓存命中、Volume 指标都不能证明当前 Snapshot 已完整恢复、R2 可直读或原图目录完整。禁止将分项结果当作容器内完整 Preflight 的 PASS。

## 云端运行条件

本阶段不触发部署。以下入口供后续完成 review、部署和运行授权后使用。在 Railway Admin 容器中使用 Python，容器不依赖 Bun。仅在受信任的运行环境填入独立核对过的目标 ID、DB Ref、Bucket 名称及完整部署 SHA。不要在参数里传入密码、密钥或连接串。

```sh
python -m scripts.migration_preflight --production \
  --project "$EXPECTED_PROJECT" --environment "$EXPECTED_ENVIRONMENT" \
  --db-ref "$EXPECTED_DB_REF" --bucket "$EXPECTED_BUCKET" --commit "$EXPECTED_COMMIT" \
  --restore-report "$DRILL_RECORD" "$PACKAGE"
```

要求 Railway 目标与参数一致，服务为 `admin`，环境为 `production`，Storage 为 `/data/gallery`。限定当前仓库的 Supabase Session Pooler、数据库 postgres、端口 5432 和 `verify-full`。缺少可信部署 SHA 或任一身份不匹配时不要绕过检查。现有演练命令 `migration:apply` 和 `migration:rollback` 仍然只接受 sandbox。

## 备份与 Restore 证据

`remote_backup` 检查 `/data/gallery/backup/events.jsonl` 的最新一次远端备份。要求同一轮的 `checked`、`restore_verified` 和 `backup_complete`，以重新打标签后的 Snapshot ID 为准。默认最多 24 小时。新一轮失败、日志缺失或时间异常均会阻止通过。

`full_restore_record` 还要求维护者提交独立的完整恢复演练记录。须先将**同一个** Snapshot 恢复到隔离环境，核对数据库、图库、Inbox 和头像，再由维护者按下表留存 JSON 文件。此文件是人工证据，CLI 只检查字段关联和时间，不会代替维护者执行恢复，也不认证签署人。

| 字段 | 值 |
| --- | --- |
| `format` | `naiwa.restore-drill.v1` |
| `project`、`environment`、`dbRef` | 对应目标的 ID 或 Ref |
| `snapshot` | `restore_verified.snapshot` 的完整 ID |
| `completedAt` | 带时区的 ISO 8601 时间，晚于备份验证且不晚于当前时间 |
| `database`、`media`、`inbox`、`avatars` | 每个字段均为独立验收的布尔值，任何缺失或失败均阻止通过 |

真实 ZIP、日志和 Restore 记录请保存在私有目录。报告仅用于预检，正式写入前仍需单独审阅迁移计划、确认备份和授权目标批次。
