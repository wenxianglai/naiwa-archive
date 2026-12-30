# 在本地演练迁入图库 · Phase 5.0C2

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

## 5. 停止实例

在启动 sandbox 的 Terminal 按 Enter。看到 `server stopped` 后，实例已退出。若需保留报告，请复制 `$work/reports` 到私有目录。临时目录包含原图、标注和演练库，系统可能清理这些文件。演练没有上传或发布到云端。
