# 在本地演练迁入图库 · Phase 5.0C2 与 C3

用 [C1 导出的 ZIP](MIGRATION_PACKAGE.md) 在独立的 PostgreSQL 中演练。以下命令适用于 macOS 或 Linux。请在 VS Code 中打开仓库根目录，准备好 Bun、项目的 `.venv` 和 PostgreSQL 服务端工具。macOS 优先使用 `/Library/PostgreSQL/18/bin`，其他安装位置由 `pg_config --bindir` 指定。

## 1. 离线校验

在 Terminal 中用实际的 ZIP 路径替换示例路径。可把文件拖到 Terminal 获取路径。

```sh
file='storage/migrations/你的迁移包.zip'
bun run migration:validate -- "$file"
```

检查 `source`、`schemaRevision`、`published`、`waiting` 和 `draftsMatched`。该命令不连接 Database。它核对 ZIP 条目、清单、SHA-256、图片格式、尺寸和 dHash。只接收 C1 的 v1 格式、`pg_0019`、未压缩的静态 JPEG 和 PNG。每个条目最多 64 MiB，整包条目合计最多 4 GiB，最多 10 万张。超限时分批导出。校验只能发现不一致，请确认文件来源可信。

## 2. 启动独立的 PostgreSQL

在另一个 Terminal 中运行以下命令。保持该 Terminal 打开。

```sh
bun run migration:sandbox
```

每次启动都会在系统临时目录创建空库 `naiwa_migration_test`，执行 Alembic Migration，并显示一行 `work='...'`。把这行复制到第一个 Terminal 中执行。后面的步骤都在第一个 Terminal 完成。

演练实例只监听私有目录里的 Unix socket。导入工具要求 socket、PostgreSQL 数据目录和目标目录配对，拒绝启用 TCP 监听的实例以及 `NAIWA_PRODUCTION=1`。无需更改项目 `.env`。不要将日常图库或共享目录指定为 `--sandbox`。

## 3. 检查 Dry Run

```sh
bun run migration:dry-run -- "$file" --sandbox "$work" > "$work/preview.json"
cat "$work/preview.json"
```

查看 `counts`、`newTags`、`newSeries` 和 `items`。Dry Run 不写入 Database、Storage 或 Inbox。上述重定向只保存预览报告。新图片的 `targetId` 在正式写入前为空。

| 状态 | 处理方式 |
| --- | --- |
| `publish` | 用目标库的 Identity 分配新 ID，保留名称、标签顺序和合集，生成预览，点赞从 0 开始 |
| `queue` | 仅写入演练 Inbox，保持待审 |
| `duplicate`、`conflict` | 相同 SHA-256 跳过。标注不同的字段列在 `differences`，保留目标数据 |
| `waiting`、`rejected`、`review_pending`、`deleted`、`merged` | 保留目标审核和合并状态 |
| `history`、`source_history`、`damaged` | 跳过涉及历史版本、来源媒体关联或目标原图异常的记录，留给人工核对 |
| `incomplete_history` | 目标库缺少换图历史，无法确认新图是否已收录。Apply 会停止，请按 `incompleteHistoryIds` 检查并恢复历史原图后重新预览 |

相同的来源 ID 不会覆盖目标 ID。标签和合集中同名的记录会复用。演练按原图 SHA-256 判断重复，不调用 AI。账号、点赞记录和 Session 不参与迁入。

## 4. 确认并写入演练库

核对报告后，将 `packageSha256` 的完整值复制到以下命令。确认值只绑定 ZIP，Apply 会按目标库当前状态重新计算计划。

```sh
bun run migration:apply -- "$file" --sandbox "$work" --confirm '替换为64位摘要'
```

检查 `imported` 和 `queued` 数量。按 `reportDirectory` 打开本次的报告目录。每次执行都有独立目录。

- `plan.json` 记录执行前的计划。
- `progress.jsonl` 逐张记录开始和完成状态。
- `result.json` 记录完成后的统计、来源 ID、SHA-256 和目标 ID。
- `drafts.json` 仅在本批新增待审图片有匹配草稿时生成。它可供审核页导入，不修改当前浏览器的草稿。

每张图片独立提交。中断后请在**原来的 sandbox** 重跑 Dry Run，再用同一个 ZIP 执行 Apply。已落库或已进入 Inbox 的原图会跳过。只有 `applying` 的记录可能已提交，请对照新报告的 SHA-256 和目标 ID。草稿文件在写入图片前保存，中断时可能包含尚未迁入的图片，等重试完成再使用。

## 5. 核验批次

保持同一个 sandbox 运行。把 Apply 输出的 `reportDirectory` 路径填入下方变量，末尾加上 `/result.json`。每次 Apply 都有自己的报告，重试报告只拥有这次重试新增的图片。

```sh
report='替换为本次的报告目录/result.json'
bun run migration:verify-import -- "$file" --sandbox "$work" --report "$report"
```

`migration:verify-import` 只读检查原始 ZIP、批次报告和实际数据。已有的 `migration:verify` 仍用于 Restore 演练。新版 Apply 在 sandbox 的 `.migration-receipts` 中另存批次记录，用于核对报告摘要、目标 ID、时间和待审文件身份。请保留该目录。旧报告缺少凭据时，工具会交叉检查计划、进度、草稿和结果，缺失或不一致时停止。核验通过仍显示 `trustedBatch: false`，仅供只读核对，无法证明批次归属或执行回滚。

| verification | 含义 |
| --- | --- |
| `verified` | 本批新增记录与 ZIP 一致。上架图检查原图、预览、名称、标签顺序、合集及互动。待审图检查文件身份、内容和审核状态 |
| `skipped` | 导入时未新增，本批不拥有这条记录。原始处理原因见 `status` |
| `blocked` | 记录缺失、标注变化、已有互动或媒体异常等。已审核后又换图的待审原图仍算已审核。无法核对待审图的目标库历史时也会阻止整批回滚。逐条查看 `issues` |
| `rolled_back` | 已按本批记录下架或隔离，原图仍保留 |

若任一目标出现 `blocked`，命令返回非零退出码。报告、草稿或校验文件被改动时，工具也会停止。缺少完成报告的中断批次不能自动回滚，请保留原始进度记录人工核对。

## 6. 预览并确认 Rollback

在演练库内暂停其他写入，先预览。不要在运行时手动改动媒体目录或报告。

```sh
bun run migration:rollback -- "$file" --sandbox "$work" --report "$report"
```

检查 `withdrawIds` 和 `quarantine`。确认后填入本次预览里的 `reportSha256`。这里使用报告摘要，与 Apply 使用的 ZIP 摘要不同。

```sh
bun run migration:rollback -- "$file" --sandbox "$work" --report "$report" --confirm '替换为报告摘要'
bun run migration:verify-import -- "$file" --sandbox "$work" --report "$report"
```

执行前会重新检查权限及整批数据。任何一项不通过都会阻止新的回滚操作。确认操作会在报告目录下创建 `rollback/`，备份并回读校验 ZIP 和报告，记录执行时间，再下架本批新增图片并将本批新增待审原图移入该目录。已存在的图片、共享标签、合集、原图和预览保留，ID 不回收。批次备份仅覆盖本次输入和报告。正式迁云前仍需独立完成 Full Backup 和 Restore 验证。

Database 和文件系统分开写入。执行中断时，部分待审文件可能已经移入隔离目录。请保留 `rollback/moves/` 中的逐图记录，在原 sandbox 用同一报告重新预览。手动移回 Inbox 的图片会阻止重试。旧版中断批次缺少记录，若出现 `untracked_quarantine`，请人工核对。完成后查看 `rollback/completed.json` 和核验结果。重复执行会跳过已处理项。

## 7. 停止实例

在启动 sandbox 的 Terminal 按 Enter。看到 `server stopped` 后，实例已退出。若需保留报告，请复制 `$work/reports` 到私有目录。临时目录包含原图、标注和演练库，系统可能清理这些文件。演练没有上传或发布到云端。
