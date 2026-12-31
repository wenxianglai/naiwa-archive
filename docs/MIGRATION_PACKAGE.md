# Migration Package Export · Phase 5.0C1

在 VS Code 中打开仓库根目录，新建 Terminal。本地 PostgreSQL 需要可以连接，导出不需要运行网站、Admin 或模型。导出期间请暂停本机审核、换图和批量入库，数据库快照无法锁定磁盘上的文件与浏览器草稿。

先用 `bun run db:status` 确认本机连接、图库路径和 Revision。将 `.env` 的 `NAIWA_MIGRATION_SOURCE` 设为本图库固定代号，默认 `naiwa-local`。不同图库请使用不同代号，同一个图库应沿用之前 [Migration Preview](MIGRATION.md) 的代号。`--source` 可单次覆盖，需以小写英文字母开头，只含小写字母、数字、下划线或连字符，最多 40 位。

## 导出

| 范围 | Bun command |
| --- | --- |
| 测试选定的已上架图片 | `bun run migration:package -- --ids 1,2,3,4,5` |
| 全部已上架图片 | `bun run migration:package` |
| 仅待审 Inbox | `bun run migration:package -- --inbox-only` |
| 全部已上架图片和待审 Inbox | `bun run migration:package -- --include-inbox` |

以上范围互斥。指定 ID 时请用逗号分隔正整数，不允许重复。若有任一 ID 缺失或未上架，整批停止。下架、复审中、已合并的来源记录和退回目录不会作为迁入候选。待审图片按 SHA-256 去重，跳过已收录图片及其已知历史。导出不执行 AI 相似度筛查。

合并后的主图仍需人工复核。由于包内省略了合并来源记录，主图会标记为 `incomplete_history`，即使合并时保留了主图原件。

使用 `--include-inbox` 或 `--inbox-only` 时，若图库已有记录但原图目录缺失，或检测到换图历史不完整，导出会停止。请检查 `NAIWA_STORAGE` 和原图备份后重试。空图库可直接导出待审图片。

普通换图的旧图摘要依赖磁盘上的历史文件。同一张图换过多次时，若仅丢失部分旧文件，工具可能无法识别这些缺失。

需要保留浏览器内待审草稿时，先在审核页导出草稿 JSON，再指定路径。例如

```sh
bun run migration:package -- --inbox-only --drafts "$HOME/Downloads/naiwa-drafts.json"
```

只打包摘要匹配的待审标注。没有匹配的草稿时 `metadata` 为 `null`，表示标注未知。有草稿时，沿用默认名称、手动清空和自定义名称分别保留为 `{"mode":"default"}`、`null` 和字符串。包里不保留原始文件名，若希望在云端保留某个文件名作为名称，请在导出草稿前显式填写。

## 输出与校验

最后一行给出 ZIP 的绝对路径。默认保存到 `storage/migrations/naiwa-migration-<来源>-<UTC 时间>.zip`。`--output` 接受独立的输出目录，路径相对于仓库根目录。该目录不能与 Storage 或 Inbox 互相包含，所在文件系统需支持硬链接。请预留原图总大小及清单所需的空间。

- `manifest.json` 保存 `naiwa.migration` 格式版本 1、来源、实际 Alembic Revision、UTC 时间、范围、匹配草稿数和历史关联计数。
- `catalog.json` 兼容 `naiwa.catalog` v1，可单独取出供 `migration:preview` 比较。已上架条目的 `id` 是来源 ID，待审条目 ID 为空。包内保留标签顺序，Preview 比较时忽略顺序。
- `originals/<sha256>.jpg` 和 `inbox/<sha256>.png` 等条目按实际 JPEG 或 PNG 格式命名。原图不重新编码，保留原始字节和可能存在的 EXIF。只收录当前原图，历史图片用摘要、关联字段及完整性标记记录，不包含历史文件和 Undo 数据。
- `checksums.json` 将除自身外的每个条目路径映射到小写 SHA-256。导出端额外在内存中校验该文件本身。

导出端和接收端使用同一套校验规则。两端都需要 `pg_0019`。每个条目最多 64 MiB，含三个 JSON 文件在内的全部条目合计最多 4 GiB，每包最多 10 万张。工具逐张解码并校验原图，写入临时 ZIP 后按迁入规则逐项回读，全部通过才发布为正式文件。校验失败时保留已有 ZIP。正常取消会清理临时文件。强制终止可能留下 `.incomplete-naiwa-migration-*`，请勿将其用作迁移包。

从本机向云主机传输前，用 `migration:validate` 记下 `packageSha256`，通过可信渠道单独保存。在接收端重新校验并对照完整摘要。仅传输 ZIP，不要复制本机 sandbox 的批次凭据或回滚目录到其他主机。迁入和回滚命令仍限隔离演练，不能直接写入生产库。

ZIP 未加密，包含原图和标注，请妥善保存。它不包含账号、点赞、密码、Session、Database Dump、模型缓存或缩略图。此命令只负责本地导出与写入校验，不上传、分配云端 ID 或改变审核状态。后续 Cloud Admin 仍须独立验证每一项，在管理员确认并满足发布规则后执行导入。

拿到 ZIP 后，可在[独立的本地 PostgreSQL 上演练迁入](MIGRATION_IMPORT.md)。
