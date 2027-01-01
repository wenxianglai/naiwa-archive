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
- 通过 WSL 使用 Windows 本机数据库时，`db:schema`、`db:schema:export` 和 `migration:package` 会按已有配置走连接桥。`db:schema:compare` 和 `migration:validate` 保持离线。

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
| `REVIEW REQUIRED` | 任意快照与采集时的仓库 Head 不一致、版本不可确认、两侧版本不同、旧快照缺少检查字段、外键触发器异常或存在对象差异。先复核迁移来源，不据此自动升级或降级。 |

默认采用 Report Only。命令正常完成返回 0，包括存在差异的情况。文件、格式或连接错误返回 1。追加 `--strict` 后，需复核时返回 2，仍会写出所请求的结果。仅比较快照内记录的版本和结构，忽略采集时间。PostgreSQL Engine 版本单独显示。

旧版 `naiwa-schema-v1` 快照可以读取。如果旧采集器缺少分区父表、复制标识等新增字段，报告会标记 `source.incomplete` 或 `target.incomplete`。即使 `changes` 为空也要重新采集两侧快照。重复 JSON 键、重复对象路径、缺少基础字段、字段类型错误或摘要格式无效均按格式错误处理。仅使用可信来源的快照，格式校验无法证明内容真实或没有遗漏整个对象。

仅授予 `version_num` 的列级 SELECT 也能读取版本。启用 RLS 时按当前账号实际可见行判断。若 Policy 隐藏了部分行，报告无法证明表中只有这些行。没有 RLS 过滤且版本表无行时才报告 `empty`。部署账号配置可对照 [Admin Health 授权](../deploy/database/03_admin_health.sql)，审计工具不会修改权限。

## 覆盖范围和限制

- 在 PostgreSQL 的一个 `REPEATABLE READ, READ ONLY` 事务中查询 `pg_catalog` 和 `public.alembic_version`。单条查询超时 10 秒，锁等待超时 2 秒。只在本事务内固定 UTC、日期与时间间隔格式、二进制和浮点数输出、标识符和字符串引用规则，减少同一表达式因连接设置不同产生的误报。
- 采集 `public` 和 `naiwa_ops` 下的表与视图、列类型、Nullable、Identity、默认值、主外键和其他约束、索引、Sequence 定义和绑定、非内部 Trigger、函数和存储过程、RLS 开关和 Policy。
- 外键的 `fk_triggers` 另行记录引用表和被引用表上的内部触发器，按表名、参照完整性函数、事件位掩码和触发模式稳定排序，忽略本机 OID 和自动生成的触发器名。普通写入会执行 `O` 和 `A` 模式。禁用（`D`）、仅复制时执行（`R`）或未观察到任何触发器的外键会列入 `foreign_keys_for_review`。即使两份快照状态相同，严格模式也会返回 2。旧快照缺少此字段时请重新采集。
- 恢复验收时请检查报告中列出的外键。重新启用触发器不会验证停用期间写入的历史行。工具只检查目录状态，不扫描数据，也不证明历史数据完整。
- 表的 `parents` 记录按继承顺序排列的父关系名，分区边界相同也能识别更换父表。`replica_identity` 在表上记录复制标识模式，在索引上表示是否选用该索引。序列的 `persistence` 区分普通与 UNLOGGED 序列。
- 普通视图的 `security_invoker` 和 `security_barrier` 未设置时均按 `false` 比较。`check_option` 区分未设置、`local` 和 `cascaded`。列的 `position` 按可见顺序从 1 开始，跳过已删除的列。PostgreSQL 18 的 NOT NULL 待验证和不继承状态按列记录，避免因自动生成的约束名不同而产生差异。
- 枚举的 `labels_sha256` 对按枚举顺序排列的标签数组计算摘要，可识别新增和重排，快照中不保存标签原文。只采集上述两个 Schema 内的枚举定义。外部 Schema 中的类型及其他自定义类型定义需另行核对。
- 采集对象 Owner、Schema / 表 / 列 / Sequence / 函数 / 枚举类型的 ACL 和 Schema 范围的默认授权。角色继承、全局默认授权和运行时有效权限仍需单独验证。角色名不同会产生授权差异。
- 不读取业务行、Sequence 当前值、连接密码或 Session 内容。默认值、函数正文、Policy 表达式等 SQL 定义仅在快照中保留 SHA-256 摘要。跨 PostgreSQL 版本或格式不同可能改变摘要，需结合 Migration 源码核对。快照不能用于 Restore。
- 快照及报告含对象名、角色名和权限信息。请保存在 `storage/schema/`，不要提交到 Git 或贴到公开 PR。自定义文件名和路径时请自行确认被 Git 忽略。
- 每份快照按编码后的 UTF-8 字节计算，导出和读取上限均为 32 MiB。差异报告不受此上限约束。工具先在目标目录写完私有临时文件，再创建硬链接发布到指定路径。请使用支持硬链接的本地文件系统。若目标已存在或写入失败，请先检查路径、权限和磁盘空间。

## 复核步骤

1. 在仓库根目录准备好开发依赖，进入 `backend` 运行离线测试。确认无数据库时仍能比较，损坏输入会被拒绝，写入中断后可安全重试。

   ```sh
   cd backend
   NAIWA_TEST_POSTGRES=0 python -m pytest -q -rs tests/test_schema_audit.py tests/test_schema_snapshot_io.py
   ```

2. 在 POSIX 环境准备 PostgreSQL 服务端工具，确保 `pg_config --bindir` 指向对应版本并使用非 root 用户。仍在 `backend` 运行下列两份测试。它们用独立临时目录、私有 Unix socket 和合成对象验证采集、权限与 RLS。使用 PostgreSQL 18 可覆盖 NOT NULL 待验证状态。

   ```sh
   NAIWA_TEST_POSTGRES=1 python -m pytest -q -rs tests/test_schema_audit.py tests/test_schema_snapshot_io.py
   ```

3. 在专用测试库中，用同一版采集器对已对齐的版本连续导出两份不同文件。只改变会话时区后执行 `db:schema:compare -- ... --strict`，预期返回 0。再在一次性测试库里改变枚举顺序、分区归属或视图选项并重新导出，比较应返回 2。检查 `--output` 中的变化字段，并确认文件中没有业务行、枚举标签或 SQL 定义原文。
