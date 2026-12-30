# PostgreSQL Schema Audit

Phase 5.0B1 提供只读检查和离线比较。它不会运行 Alembic Migration、修改 Revision、启动 PostgreSQL 或自动连接第二个环境。无需启动网站或 Admin。

## 在 VS Code 使用

打开项目根目录，在 Terminal 执行以下命令。前两条使用与 `bun run db:status` 相同的 `NAIWA_DB_*` 环境变量及本机 `.env`。请先确认当前 Terminal 对应的环境。Production 建议在已有只读连接的独立环境中导出，只传回快照，保留本地开发配置。

```sh
bun run db:schema
bun run db:schema:export -- storage/schema/naiwa-schema-local.json
```

- `db:schema` 列出 PostgreSQL 版本、Database Revision、当前 checkout 的 Alembic Head、对象计数与表名。Revision 一致仅表示版本标记相同。
- `db:schema:export` 省略路径时自动写入 `storage/schema/naiwa-schema-<UTC 时间>.json`。导出和报告均拒绝覆盖已有文件。相对路径以项目根目录为准。
- 两个环境建议使用同一 commit 的采集器。准备好第二份快照后，在本地离线比较。使用下面的命令时，请将第二个路径换成实际收到的文件名。

```sh
bun run db:schema:compare -- storage/schema/naiwa-schema-local.json storage/schema/naiwa-schema-production.json --output storage/schema/naiwa-schema-diff.json
```

## 如何读报告

左侧是 Source，右侧是 Target。以上面的顺序比较时，`added` 表示仅云端存在，`removed` 表示仅本地存在，`changed` 在 JSON 的 `before` 和 `after` 中列出变化字段。对象路径按数组记录，避免名称中的点号导致误判。Terminal 优先展示结构差异，每个 Schema 最多展示 30 项，`--output` 保留全部差异。

| 信号 | 建议处理 |
| --- | --- |
| `public` | 核对表、字段、关联、函数和授权差异。相同 Revision 仍可能存在结构差异。 |
| `naiwa_ops` | 单独复核部署对象，如 `revision`、`publish`。仅云端存在可能符合预期，仍在报告中保留。 |
| `denied` | 缺少 Schema USAGE、版本列 SELECT、Policy 所需权限，或当前账号受 RLS 限制且没有可见行。请核对运行账号的实际权限。 |
| `absent`、`empty`、`invalid`、`multiple` | 版本表不存在、行为空、格式异常或有多个版本，先确认来源。 |
| `REVIEW REQUIRED` | 任意快照与采集时的仓库 Head 不一致、版本不可确认、两侧版本不同或存在对象差异。先复核迁移来源，不据此自动升级或降级。 |

默认采用 Report Only。命令正常完成返回 0，包括存在差异的情况。文件、格式或连接错误返回 1。追加 `--strict` 后，需复核时返回 2，仍会写出所请求的结果。只比较快照内记录的版本和结构，忽略采集时间；PostgreSQL Engine 版本单独显示。

仅授予 `version_num` 的列级 SELECT 也能读取版本。启用 RLS 时按当前账号实际可见行判断。若 Policy 隐藏了部分行，报告无法证明表中只有这些行。没有 RLS 过滤且版本表无行时才报告 `empty`。部署账号配置可对照 [Admin Health 授权](../deploy/database/03_admin_health.sql)，审计工具不会修改权限。

## 覆盖范围和限制

- 在 PostgreSQL 的一个 `REPEATABLE READ, READ ONLY` 事务中查询 `pg_catalog` 和 `public.alembic_version`。单条查询超时 10 秒，锁等待超时 2 秒。
- 采集 `public` 和 `naiwa_ops` 下的表与视图、列类型、Nullable、Identity、默认值、主外键和其他约束、索引、Sequence 定义和绑定、非内部 Trigger、函数和存储过程、RLS 开关和 Policy。
- 普通视图的 `security_invoker` 表示是否按调用者的权限访问底层关系，未设置时按 `false` 比较。列的 `position` 从 1 开始，按表或视图中的实际顺序编号，跳过已删除的列。旧快照缺少这些字段，请用同一版工具重新采集两侧快照。
- 采集对象 Owner、Schema / 表 / 列 / Sequence / 函数的 ACL 和 Schema 范围的默认授权。角色继承、全局默认授权和运行时有效权限仍需单独验证。角色名不同会产生授权差异。
- 不读取业务行、Sequence 当前值、连接密码或 Session 内容。默认值、函数正文、Policy 表达式等 SQL 定义仅在快照中保留 SHA-256 摘要。跨 PostgreSQL 版本或格式不同可能改变摘要，需结合 Migration 源码核对。快照不能用于 Restore。
- 快照及报告含对象名、角色名和权限信息。请保存在 `storage/schema/`，不要提交到 Git 或贴到公开 PR。自定义文件名和路径时请自行确认被 Git 忽略。仅比较可信来源的快照，输入上限为每份 32 MiB。
