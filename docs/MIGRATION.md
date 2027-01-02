# Migration Preview · Phase 4.0C

用两份目录清单预估将图库 B 合入基准库 A 时需要处理的冲突。每人只需访问自己的 PostgreSQL 和图片目录。比较在本机离线完成，无需启动 Local Admin、配置云服务器或下载模型。两个命令都只新增 JSON 文件，不改动图库、Inbox 或浏览器草稿。当前没有执行迁移的命令。

需要连同图片原文件打包时，使用 [Migration Package Export](MIGRATION_PACKAGE.md)。以下 JSON 清单命令仍用于离线比较。

含 GIF 的图库、换图历史或待审目录请使用 [Full Backup 和隔离恢复](GIF.md#备份与恢复)。旧版静态图库比较和导出工具遇到 GIF 会中止，不用它们迁移 GIF。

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
- 待审草稿的 `metadata.name` 为 `{"mode":"default"}` 时表示沿用默认名称，为 `null` 时表示手动清空。两者会在 `differences.name` 中显示为冲突。早期清单未区分这两种情况，比较旧草稿时请用新版工具重新导出双方清单。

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

<a id="restore"></a>
## 4. Migration Verification 与隔离 Restore · Phase 4.0D

这一步回答“这份备份能否在独立环境还原，恢复结果是否与备份时一致”。输入为 **本人可信的完整备份目录**。4.0C 的目录清单和比较报告不能恢复图片或账号。全程不会把 B 合入 A，也不会切换原图库、启动服务或上传文件。

| 命令 | 输入与作用 |
|---|---|
| `backup:verify -- 路径 --check-dump` | 对原备份做文件校验和 dump 解码，不执行 SQL |
| `migration:restore -- 路径 --target 隔离名` | 保留独立副本并立即核对。Full 还需要同名本机空库及 `--trusted` |
| `migration:verify -- 路径 --target 隔离名` | 使用原备份和上次成功恢复的隔离目标只读复查，不重复执行 Restore |

### 准备

- 从 VS Code 的项目根目录运行，使用已安装的 Bun、Backend 和 Frontend 依赖。先暂停写入，在原浏览器的 Local Admin 导出草稿。详见 [Backup 操作](ADMIN.md#integrity)。
- 先运行 `bun run backup:list`。用实际路径替换下面的示例。一次完整演练需为整个备份的副本，以及 PostgreSQL 另一个完整数据库、索引和临时写入预留空间。脚本只能检查副本所在磁盘的基本空间，数据库可能在另一块盘。
- 目录在 `storage/restores/隔离名/data/`，包含原始层级、空目录和重复文件。Full 副本也含数据库 dump 和账号信息。输出受 Git 忽略，仍需按私人备份妥善保管。
- 仅恢复自己的可信备份。Full Restore 会执行 dump 中的 SQL，checksum 无法验证发送者身份。不要使用来自队友、公共链接或其他未经确认来源的 dump。交换数据范围时只分享已审核的 4.0C 清单。

### 快速演练 Inbox

无需 PostgreSQL。以下为 macOS 的 VS Code Terminal 示例。请把变量值换成自己生成的路径。

```sh
bun run backup:inbox -- --drafts "$HOME/Downloads/naiwa-drafts-2026-12-28.json"
source_dir="storage/backups/inbox-实际时间戳"
bun run migration:restore -- "$source_dir" --target naiwa_restore_queue01
bun run migration:verify -- "$source_dir" --target naiwa_restore_queue01 --json
```

Inbox 单独恢复无法知道哪些图片已入库。按文件夹划分待审和退回，同一摘要只统计一次，待审优先。原文件的所有副本都保留。需要核对已入库记录时使用 Full。

### Full Backup 与 pgAdmin 4

1. 在 VS Code Terminal 运行 `bun run db:status` 核对来源，运行 `bun run backup:full -- --drafts "$HOME/Downloads/naiwa-drafts-2026-12-28.json"` 创建一份新备份。无草稿时可以省略 `--drafts`。已有备份可直接使用。
2. 在 pgAdmin 4 展开本机对应的 PostgreSQL，用有建库权限的账号右键 **Databases → Create → Database**。将 Database 填为 `naiwa_restore_check01`，Owner 选本机项目账号，默认 `naiwa_app`。建议在 Definition 选 `template0` 和 `UTF8`。保存后保持空库，不运行 Alembic，不改项目 `.env`。无需授予项目账号建库权限。
3. 确认目标与 `db:status` 中的库不同。保持目标无人使用。在 VS Code 运行以下命令。每次新的恢复都换一个未用过的名称。

```sh
source_dir="storage/backups/full-实际时间戳"
bun run backup:verify -- "$source_dir" --check-dump
bun run migration:restore -- "$source_dir" --target naiwa_restore_check01 --trusted
bun run migration:verify -- "$source_dir" --target naiwa_restore_check01 --json
```

4. 在 pgAdmin 4 刷新隔离库，选择 **Query Tool**。确认窗口指向隔离库，再与报告中的计数对照。

```sql
SELECT current_database(),
       count(*) FILTER (WHERE deleted_at IS NULL AND merged_into_id IS NULL) AS published,
       count(deleted_at) AS deleted,
       count(merged_into_id) AS merged,
       coalesce(sum(likes), 0) AS likes,
       (SELECT count(*) FROM public.users) AS users,
       (SELECT count(*) FROM public.user_likes) AS user_likes
FROM public.memes;
```

### 阅读报告与处理故障

两条命令均支持 `--json`。已通过和有警告的 Exit code 为 0，阻塞为 1。自动化要求全部通过时还要检查 `status == "passed"`。

- **passed** 表示已核对这份备份范围内的恢复结果。新 Full 在同一个 PostgreSQL snapshot 上执行 pg_dump、统计账号总数和生成数据摘要。恢复后检查 revision、在架、下架、合并、点赞、Tag 和 Series、媒体文件、历史关联、未验证的外键与 ID sequence。报告不列个人明细。点赞包括历史点赞数，另检查每张图的总数是否等于历史值加账号点赞数。
- **warning** 需要核对 `warnings`。例如备份未附草稿、旧备份没有同批次统计，或发现未引用文件。草稿通过独立 Bun 进程运行现有 Local Admin 导入逻辑，使用空的内存存储验证导入和回读。`restored` 是演练成功的待审项，`missing` 未匹配，`decided` 已处理。不写入真实浏览器，不验证设备存储配额。需要在另一浏览器使用草稿时仍须在正确的审核队列中手动预览和确认。
- **blocked** 不要继续切换或迁移。先运行 `backup:verify` 核对原件，再查看 `errors`。`fingerprints.tags` 表示 Tag 内容不一致，`sequence.memes` 表示下一次分配图片 ID 可能出错。遇到非空库、目录重名、空间不足或中断，保留原件和现场，排除问题后换新名称重试。不会清空旧库或覆盖任何目标。仅当首轮恢复没有阻塞项时才创建 `completed.json`，复查会重新核对实际文件与数据库。
- Full Restore 支持 `pg_0008`、`pg_0009`、`pg_0011`、`pg_0017`、`pg_0018`、`pg_0019` 和 `pg_0020`，按原版本恢复。其他版本会在写入目标前停止。恢复工具不更改本分支的数据库迁移版本，启动应用时仍需使用与数据库匹配的代码。
- 新备份的核对字段位于 `manifest.json` 的 `verification` 中。`pg_0008` 保留原核对方式，账号只核对总数。`pg_0009` 对 16 张业务表逐表核对行数与内容摘要，覆盖账号、Session、登录限流、历史访客和查重数据。请在恢复后启动 API 前完成核对，新的请求可能改变限流计数。`pg_0011` 另外纳入登录用户名、个人头像字段和头像文件检查。`pg_0017` 至 `pg_0020` 对 20 张业务表逐表核对行数与内容摘要，包括账号、会话、登录限流、投稿、评论、投票和通知。另检查个人头像文件和投稿、评论、通知的 ID 序列。早期 Full 缺少同批次统计时会有警告，建议重新备份后再做恢复演练。旧 `pg-*` 继续使用 [原恢复流程](ADMIN.md#backup)。

### 云端交接范围

本阶段交付本地导出格式、离线比较和本机验证命令。`database/archive.dump` 用于可信的数据库恢复，`media/`、`inbox/`、可选的 `drafts/drafts.json` 与清单应按同一批次保存。未来可用相同的统计和摘要字段比对目标端数据。当前没有实现网络上传、云端接收、正式库写入、两库自动合并或多人同步。请勿把这些目录提交 Git 或放入公开的静态资源目录。
