# Migration Preview · Phase 4.0C

用两份目录清单预估将图库 B 合入基准库 A 时需要处理的冲突。每人只需访问自己的 PostgreSQL 和图片目录。比较在本机离线完成，无需启动 Local Admin、配置云服务器或下载模型。两个命令都只新增 JSON 文件，不改动图库、Inbox 或浏览器草稿。当前没有执行迁移的命令。

## 1. 两人分别导出

先约定固定的图库代号，例如 `mac` 和 `team`。每个独立图库使用一个不同的代号，后续导出沿用原代号。使用小写英文字母开头，其余可用小写字母、数字、下划线和连字符，最多 40 位。代号由维护者指定，程序无法证明两个不同代号一定来自不同的库。

在 VS Code 打开项目根目录，选择 **Terminal → New Terminal**。先用 `bun run db:status` 核对本机配置。暂停审核、换图和导入，等导出完成再继续。数据库使用只读事务，磁盘文件没有跨库快照。建议先运行 [Storage Integrity Check](ADMIN.md#integrity)。

基准库 A 的维护者执行

```sh
bun run migration:export -- --source mac
```

图库 B 的维护者在自己的电脑执行

```sh
bun run migration:export -- --source team
```

每次会在 `storage/migrations/` 下生成带时间戳的 `naiwa-catalog-*.json`，Terminal 最后一行是完整路径。输出目录由 Git 忽略。

- 默认包括已收录、下架和已合并的记录，以及名称、Tag、Series、尺寸、原图 SHA-256、dHash 和可识别的历史关联。不包含图片文件、Inbox 文件名、本机文件路径、用户资料、密码摘要、Session、Recovery Code、点赞记录或密钥。
- **分享前先检查 JSON**。清单未加密，标注本身可能包含私人信息。只在双方同意范围内私下交换对应清单。不要发送 Full Backup、数据库 dump、草稿原文件或 `.env`。
- 如果双方也要比较待审和退回图片，在各自的命令加 `--include-inbox`。同一份原图按已收录及其历史、待审、退回的顺序去重。只扫描 Local Admin 识别的目录和图片类型。
- 浏览器草稿需要先在审核页导出。另加 `--drafts` 时，只收录与待审图片 SHA-256 对应的标注。缺少草稿的图片保留 `metadata: null`，表示标注未知。不会按文件名推测，也不会将未知标注当成空标注。

例如，将下面的路径替换为自己的草稿文件。相对路径从项目根目录算起。

```sh
bun run migration:export -- --source mac --include-inbox --drafts "$HOME/Downloads/naiwa-drafts-2026-12-28.json"
```

## 2. 在一台电脑比较

把双方同意交换的清单放到同一个 `storage/migrations/` 下。下面为方便输入，将两份清单分别命名为 `mac.json` 和 `team.json`，也可以直接用各自实际路径。**第一个文件是基准库 A，第二个文件是待比较库 B。**

```sh
bun run migration:preview -- storage/migrations/mac.json storage/migrations/team.json
```

核对 Terminal 中的方向 `team → mac`、清单版本和两个图库的记录数。打开最后一行指向的 `naiwa-preview-*.json`。比较不访问数据库，重复比较同一对文件会生成内容相同的报告。若想反向检查，交换两个文件的位置再运行。

## 3. 看报告

`base` 和 `incoming` 分别列出 A 和 B 的来源代号、清单版本、导出时间、范围及规范化内容指纹。先检查范围是否一致。两边没有提供相同范围时，新增候选仅代表在所给清单中没有找到对应项。计数 `counts` 按 B 的记录统计，一张图可同时命中多个分类。基准库的原图或历史问题另见 `base_issues`，包括只在 A 中存在的记录。

`rows` 每条对应 B 的一张图。图库记录用来源代号和原 ID 定位，Inbox 条目用来源代号和 SHA-256 定位。建议按以下顺序查看。

| 字段或标记 | 含义与处理 |
| --- | --- |
| `missing` / `checksum_mismatch` / `invalid` | 原图缺失、摘要不符或无法解码。先核对图库目录和备份。 |
| `history` / `incomplete_history` | 发现换图、合并、下架或历史不完整。查看 `related`、`merged_into`、`media_owner` 和清单中的 `previous`。普通换图的旧文件归属可能只能从文件编号推断。 |
| `id_collision` | `collision` 是 A 中同号不同图的记录。不得用 B 的 ID 覆盖它。 |
| `identical` | 两边当前原图 SHA-256 一致且原图检查通过。对应记录在 `matched`。 |
| `metadata` / `state` | 查看 `differences` 中的名称、Tag、Series 差异及两边的 `state`。Tag 顺序不影响比较。退回和下架不会自动转为发布。 |
| `new` / `similar` | 新增候选可能仍需复核。对不同原图用 dHash 距离不超过 6 的最接近已发布图作提示，保留高清版本的候选资格。 |

例如 B 的 #7 与 A 的 #42 原图相同，A 的 #7 是另一张图。报告会同时列出 `matched.id = 42` 与 `collision.id = 7`，建议人工复核。若只有 Tag 不同，打开 `differences.tag` 查看两边的值。

- `suggestion = reuse` 仅在两边都已发布、原图一致且无其他冲突时建议沿用 A 的现有 ID，见 `proposed_base_id`。
- `suggestion = new` 表示单纯的新增候选。其他情况标为 `review`。两者均不分配 ID，不合并标注，不发布图片。
- 清单必须是 `naiwa.catalog` v1，单份最多 64 MiB、10 万条。相同来源代号、重复 ID 或摘要、无效格式都会中止比较。检查路径时请使用实际文件，避免符号链接。
- 预览只描述导出当时的状态。正式迁移前必须重新验证双方来源、原图、标注及审核状态，并先完成备份与恢复验证。
