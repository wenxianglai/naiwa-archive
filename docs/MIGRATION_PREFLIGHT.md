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
- `revision` 和 `schema_objects` 检查 pg_0020、Identity、原图摘要唯一约束和排行索引。排行索引须符合迁移定义，包括 B-tree 的 `(likes, id)` 键顺序、排序方向和排除已删除、已合并图片的谓词。
- `schema_objects.invalidLabelTables` 列出无法确认写入条件的标签表或系列表。检查 ID 是否由 Identity 或绑定的序列默认值生成，以及 `name` 是否有可供 `ON CONFLICT (name)` 使用的即时、有效、非部分唯一索引。自定义默认表达式可能需要人工复核。
- `identity` 检查图片、标签和系列的 ID 序列与表的关联、使用权限、步长、缓存、循环配置以及是否落后于表中最大 ID。`invalidSequences` 列出异常表。`maxId` 和 `sequenceLast` 仍指图片。Production 要求已有图片。
- `id_capacity` 在提供 ZIP 时比较三条序列的剩余容量与去重后要发布的图片及新增标签、系列数量。`insufficient` 列出容量不足的表。`RESTART WITH` 不改变起始值。若目录未显示上次使用的 ID，预检在有权时只读查询序列的 `last_value` 和 `is_called`，未调用的当前值也算一个可用 ID。预检不调用 `nextval`，不锁定或预留 ID。正式迁移前应暂停写入并重新核对。
- 只有 `USAGE` 时，未调用序列的剩余容量可能无法确认。`identity.unknownCapacity` 列出此类表。仅当本批次需要从这些表分配 ID 时，`id_capacity.unknown` 才会列出对应表并阻断导入。请管理员核对重置记录、实际剩余容量和读取权限。如需临时读取指定序列，单独审批后再运行预检，维护结束后撤去临时授权。不要为通过检查而消耗或重置 ID。
- `storage` 检查图库根目录、`original`、`320`、`640` 和 Inbox 是否可写、可进入，取各目录所在卷的最小可用空间。sandbox 允许尚未创建的目录，检查时不会创建目录或试写文件。空间估算包含两倍 ZIP 大小和潜在预览像素空间，不含完整数据库备份。另核对当前图库原图的大小、SHA-256 和已知历史。
- `projection` 复用 C2 的 SHA-256 比对逻辑，输出各类候选数量和预计新增的 Tag、Series 数量。存在冲突或需复核的记录时请逐条核对。聚合数字不授权写入。
- `permission_legacy_likes` 保护旧匿名点赞路径。只允许读取 `visitor_likes.meme_id`。权限缺失、RLS 可能隐藏记录或授权范围过大时停止迁移。见下方维护步骤。
- `rollback_reads` 和 `permission_ingest` 按 [02_operations.sql](../deploy/database/02_operations.sql) 核对管理员的表权限、管理策略和适用的限制性策略，避免将被 RLS 隐藏的关联记录误判为不存在。
- `permission_publisher` 和 `permission_backup` 核对登录、连接、Schema、发布所需列以及备份覆盖的表、序列和读取策略。`publish_triggers` 核对图片表触发器的事件、列范围、执行方式和函数所有者。自定义的等价策略或索引也可能触发阻断，请人工复核差异。正式维护前仍须由管理员独立执行 [verify.sql](../deploy/database/verify.sql) 并做完整 Schema Audit，检查额外授权、版本行和函数定义。
- `publish_queue` 仅用现有列权限读入队时间。非空队列提示 WARNING，超过 15 分钟的积压提示 BLOCKED。空队列不能证明 Publisher 正在运行。另核对 Railway 的最近一次任务结果。
- `r2_sample` 选取一张长边最大的可见图片，读取原图验证摘要，并对不同的预览 key 执行 HEAD。抽样不能证明所有对象可用或具备写入权限。

## 旧匿名点赞的临时权限

C3 通过 `EXISTS (SELECT meme_id FROM public.visitor_likes WHERE meme_id = ...)` 检查旧互动。即使图片的点赞数为零，也必须能看见对应记录。只读 Preflight 不尝试修复权限，也不把查不到的记录视作零。现有 Sandbox 流程不依赖以下授权。

物理删除图片和访客都会级联删除旧点赞。后台回收与恢复图片只更新 `deleted_at`。新库的 02 脚本已经撤去 `naiwa_admin` 对图片的物理删除权限。`verify.sql`、04 和预检都会拒绝该角色对任一父表仍有 `DELETE` 或 `TRUNCATE` 的配置。

1. 先保持当前授权执行 Preflight，核对 `pg_0020`、表所有者、RLS、现有 grants 和 policies。确认数据库为预期的独立项目并已配置 Admin Health。旧库请按[后台检查权限](PRODUCTION.md#后台检查权限)先复核原有图片删除授权。
2. 仅在获得单独批准后，由项目管理员在维护窗口手动执行 [04_migration_likes.sql](../deploy/database/04_migration_likes.sql)。脚本创建只面向 `naiwa_admin` 的 SELECT policy 和不可转授的单列读取权限。该角色可以统计每张图片的旧点赞次数。04 不授予读取访客标识或修改点赞的权限。若已持有访客读写权限或点赞表授权，先停止并核对来源。脚本不可重复执行，也不会随 Alembic、发布或 Preflight 自动运行。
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

`remote_backup` 读取 `/data/gallery/backup/events.jsonl`。文件末尾必须依次为远端的 `backup_start`、`snapshot`、`checked`、`restore_verified`，以及整轮的 `backup_complete`。要求原快照 ID 与检查、恢复记录一致，重新打标签后的 ID 独立且有效。所有时间须带时区、顺序正确且不晚于当前时间，验证时间距现在最多 24 小时。

[备份程序](../deploy/cloud/admin/cloud_backup.py) 在开始采集前记录 `collection_start`。一旦有新记录，即使连接数据库时就失败，也不会沿用上一轮成功结果。旧版完整的五条尾部记录仍可读取。日志无法证明定时任务确实启动或成功写入首条记录，请另查任务状态。预检不会启动备份。

`full_restore_record` 还要求维护者提交独立的完整恢复演练记录。须先将**同一个** Snapshot 恢复到隔离环境，核对数据库、图库、Inbox 和头像，再由维护者按下表留存 JSON 文件。此文件是人工证据，CLI 只检查字段关联和时间，不会代替维护者执行恢复，也不认证签署人。

| 字段 | 值 |
| --- | --- |
| `format` | `naiwa.restore-drill.v1` |
| `project`、`environment`、`dbRef` | 对应目标的 ID 或 Ref |
| `snapshot` | `restore_verified.snapshot` 的完整 ID |
| `completedAt` | 带时区的 ISO 8601 时间，晚于备份验证且不晚于当前时间 |
| `database`、`media`、`inbox`、`avatars` | 每个字段均为独立验收的布尔值，任何缺失或失败均阻止通过 |

真实 ZIP、日志和 Restore 记录请保存在私有目录。报告仅用于预检，正式写入前仍需单独审阅迁移计划、确认备份和授权目标批次。

## 本地回归与复核

1. 使用开发依赖和合成数据，从仓库根目录执行以下离线测试。云端服务调用由测试替代。SQLite 模式会跳过 PostgreSQL 专属用例。

   ```sh
   python -m pytest -q -rs deploy/cloud/tests
   cd backend
   NAIWA_TEST_POSTGRES=0 python -m pytest -q -rs tests/test_migration*.py tests/test_preflight_cloud.py
   ```

2. 继续在 `backend` 目录，仅当 `NAIWA_DB_*` 已指向专用、可丢弃的 PostgreSQL 测试库时执行下一条命令。测试会创建并删除临时 Schema。核对错误索引和缺失默认值被拒、序列重置后恰好够用的 ID 通过、少一个 ID 时阻断，以及检查前后序列值不变。

   ```sh
   NAIWA_TEST_POSTGRES=1 python -m pytest -q -rs tests/test_migration*.py tests/test_preflight_cloud.py
   ```

3. 在安装 Docker 且本地已有 `postgres:17` 镜像时，从 `backend` 执行 `python ../deploy/database/check_local.py`。脚本只对新建的容器执行部署脚本、授权与撤销。它先验证正常配置，再逐项修改 RLS、GRANT 和触发器并回滚各场景，最后使用备份角色导出，在另一数据库恢复并核对历史点赞。
4. 按文首命令对同一合成包连续运行两次。两次的 `projection` 和序列值应相同。省略 ZIP 应得到 WARNING，提供损坏的 ZIP 应得到 BLOCKED。核对 sandbox 中没有因此新增图库、Inbox 或导入报告。
