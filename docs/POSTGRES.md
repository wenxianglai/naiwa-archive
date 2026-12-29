# 奶蛙档案馆 · PostgreSQL 18 和 pgAdmin 4 实操

目标是亲自跑通一次完整流程。在 Local Admin 导入一张图，在 pgAdmin 查到它，再从 API 看到相同的 ID、tag 和 series。也可以在 VS Code 打开 [只读 SQL 练习](queries.sql) 和本指南，左右分栏操作。

## 1. 先分清各个程序的职责

[![本机后台审核通过后把图片信息写到 PostgreSQL，把文件写到图片目录。pgAdmin 查看记录，图库 API 同时读取记录和文件。](diagrams/postgres.svg)](diagrams/postgres.svg)

批量送审脚本只查重和写入审核队列。管理员在本机后台（`8765`）完成水印检测并审核通过后，图库 API（`8000`）才会展示图片。用 pgAdmin 或 psql 连接 PostgreSQL（`5432`），可以在 `naiwa_archive` 的 `public` 下查到图片编号和标签。原图和缩略图默认保存在 `storage/postgres/`。备份时两处都要保存。

- **PostgreSQL Server** 是存取数据的后台进程。它可以同时管理多个 database。项目使用 `naiwa_archive`，其中的 `public` 是 schema，像存放 tables 的目录。schema 名叫 public 并不代表网站可以公开访问它。
- **pgAdmin 4** 是可视化 client。**psql** 是命令行 client。它们连接同一个 Server。退出 client 后，Server 和数据仍在。浏览器里不要把 5432 当网站打开。
- **SQLAlchemy** 让 Python 程序使用 models 和 SQL 访问 database。**Alembic** 按 revision 创建或升级表结构。运行 migration 不会扫描本地图片。
- **Local Admin** 负责日常导入和标注，**API** 提供前端访问。两者关闭后仍可用 pgAdmin 查数据。Mock API 单独使用临时 SQLite，重启会重置，不能用它核对真实图库。
- **Role** 是 PostgreSQL 的身份。`postgres` 用于初始化管理，`naiwa_app` 拥有项目 database。将来网站注册的用户会是 `public.users` 里的一行，每个人无需单独创建 PostgreSQL Role。

## 2. VS Code 启动顺序

用 **File → Open Folder…** 打开含有 `.vscode`、`backend`、`docs` 的项目根目录。按 **⇧⌘P → Tasks: Run Task**。

| 顺序 | Task | 用途 |
| --- | --- | --- |
| 首次配置 | Naiwa: Setup PostgreSQL | 已完成并显示「已连接」即可跳过 |
| 建表或升级 | Naiwa: Migrate Database | 运行 Alembic。重复执行会跳过已应用的 revision |
| 检查 | Naiwa: Database Status | 查看 host、port、database、schema、媒体目录、revision 和已收录数量 |
| 日常使用 | Naiwa: Local Admin | 自动执行 migration，打包后台的页面，在 8765 启动并打开。要先装好前端的包，见 [Admin 指南](ADMIN.md) |
| 前端联调 | Naiwa: API (PostgreSQL) | 自动执行 migration，在 8000 启动 |
| 验证代码 | Naiwa: Run Tests (PostgreSQL) | 在本机开发库使用随机临时 schema 和临时媒体目录，结束时清理。不要针对生产库运行 |

初始化只需做一次。日常可以直接启动 Local Admin 和 API。每个服务占一个 Integrated Terminal。停止时选中对应 Terminal 按 **Ctrl+C** 或用 **Tasks: Terminate Task**。只关闭网页不会停止服务。日常无需停止或重启 PostgreSQL。

首次克隆时先按 [README](../README.md) 安装 Python 依赖。本机已有 PostgreSQL 在 5432 运行时，Setup task 提示输入安装时设置的 `postgres` 密码。输入不回显。工具创建 `naiwa_app` 和 `naiwa_archive`，把自动生成的项目密码保存在根目录 `.env`。它不保存管理员密码，不重置现有 Role，不覆盖已有配置。已有其他配置时可参照 [.env.example](../.env.example) 手动填写主机、端口、库名、账号和密码。环境变量优先，修改后重启相关 task。不要分享或提交 `.env`。

### Phase 4.1C 升级

在 VS Code 停止服务，先执行 `bun run db:backup`，确认备份成功后依次执行 `bun run db:migrate`、`bun run db:status`。目标为 `pg_0011`。启用 Runtime Role 的环境需重新执行 [02_runtime_grants.sql](../backend/sql/02_runtime_grants.sql)。

### 从旧版 `pg_0007` 升级

部分本地账号库的版本号是 `pg_0007`，同一 schema 下已有登录限流表 `auth_throttles`，但缺少查重表 `duplicate_candidates`。如果你的库符合这三个条件，先按第 7 节备份，再运行 **Naiwa: Migrate Database**。无需手动改版本号或删除限流表。

`pg_0008` 会先补建查重表，再创建引用它的合并记录表。`pg_0009` 会保留已有的限流记录。升级完成后，按第 3 节检查版本号是否为 `pg_0011`。

## 3. 在 pgAdmin 4 添加项目连接

1. 用 Spotlight 搜索 **pgAdmin 4**，或 Finder 打开 Applications → PostgreSQL 18 → pgAdmin 4。若提示设置 pgAdmin Master Password，它用于 pgAdmin 本身，与连接项目的密码用途不同。
2. 在左侧 **Object Explorer** 找到 **Servers**。右键 → **Register → Server…**。已有 PostgreSQL 18 连接也可以保留。新建连接只添加一条可识别的连接记录，方便以后确认自己正用哪个 Role。
3. 在 **General** 和 **Connection** 标签页填写下表。详见 [pgAdmin Server Dialog](https://www.pgadmin.org/docs/pgadmin4/latest/server_dialog.html)。

| Tab | Field | 填写内容 |
| --- | --- | --- |
| General | Name | Naiwa Local |
| Connection | Host name/address | 127.0.0.1 |
| Connection | Port | 5432 |
| Connection | Maintenance database | naiwa_archive |
| Connection | Username | naiwa_app |
| Connection | Password | VS Code 打开项目根目录的 .env，仅复制 NAIWA_DB_PASSWORD 等号右侧的值 |

4. 点 **Save**。依次展开 **Servers → Naiwa Local → Databases → naiwa_archive → Schemas → public → Tables**。若界面没有变化，右键 **Tables → Refresh**。
5. 右键 **memes → View/Edit Data → All Rows**。现在可以看到列名。空库只显示列名。已有大量数据时可用 **First 100 Rows**。这里能编辑数据，建议只查看，日常修改请使用 Local Admin，以便同步处理图片、标签和关联记录。
6. 右键 **naiwa_archive → Query Tool**。复制下面的 SQL 到上方编辑区，选中要执行的语句，点击工具栏的执行按钮，查看下方 **Data Output**。报错看 **Messages**。每次导入后需重新执行查询。参见 [Query Tool](https://www.pgadmin.org/docs/pgadmin4/latest/query_tool.html)。

```sql
SELECT current_database(), current_user, current_schema();
SELECT version_num FROM public.alembic_version;
SELECT count(*) AS total FROM public.memes WHERE deleted_at IS NULL AND merged_into_id IS NULL;
```

分别运行三句。应依次看到 `naiwa_archive / naiwa_app / public`、`pg_0011` 和当前数量。若第一句显示 database 为 `postgres`，从正确的 database 重新打开 Query Tool。

## 4. 亲自导入一张真实图片

1. 在启动的 [Local Admin](http://127.0.0.1:8765/) 里打开 **图片**，按 **上传图片**，选择一张你打算正式收录的图片。旧图库可从项目内 `storage/original/` 选择。想保留第一张的编号顺序就先选 `1.jpg`。
2. 例如标签写「经典，神圣」，再按 **送审 1 张**。到 **审核** 页点 **去水印高清**，核对后按 **通过**。正式上架会占用编号。然后在列表里点这张图片，在 **新合集** 里写「神圣奶蛙」，按 **保存**。
3. 在 pgAdmin 重新执行上面的 count。新空库导入一张后应从 0 变成 1。执行下面的查询检查文件信息。

```sql
SELECT id, extension, width, height, file_size, series_id, likes, created_at
FROM public.memes
ORDER BY id DESC LIMIT 10;
```

4. 打开 [图片列表](http://127.0.0.1:8000/api/v1/memes)。若首张图 ID 为 1，可点 [详情](http://127.0.0.1:8000/api/v1/memes/1)、[320 预览](http://127.0.0.1:8000/api/v1/memes/1/image?size=320)、[原图](http://127.0.0.1:8000/api/v1/memes/1/image)。其他 ID 替换 URL 中的数字。
5. 再点这张图片，修改一个标签，按 **保存**，重新运行 [练习 4](queries.sql) 并刷新详情页。API 和 pgAdmin 应同时显示新标签。用 [Swagger UI](http://127.0.0.1:8000/docs) 登录，再用 PUT like 点赞两次，重新查询 likes 应仅增加一次。DELETE like 可取消本次点赞。

若只想检查旧图能否被读取，从 VS Code 项目根目录运行以下命令。它不写入图片或 database。正式导入方法见 [Batch Import](IMPORT.md)。

```sh
cd backend
../.venv/bin/python -m scripts.import_images ../storage/original --dry-run
```

## 5. 为什么 memes 里看不到 tag 数组

| Table | 作用 |
| --- | --- |
| memes | 图片编号、尺寸、文件大小、hash、series_id、likes、时间等 |
| series | 每个系列一行。memes.series_id 引用这里的 id，可为空 |
| tags | 每个标签一行，相同名称复用 |
| meme_tags | 每一行关联一张图和一个 tag。position 保留标签顺序 |
| restore_sources | 保存修复图对应的原图摘要，供 Restore 使用。 |
| similar_memes | 每一行是一张图和一张像它的图。position 为 0 的最像，见 [更新相关奶蛙](IMPORT.md#similar) |
| visitors、visitor_likes | 保留旧访客关系，账号 API 不再使用 |
| users、avatars | 用户和官方头像，允许同名和共享头像 |
| sessions、user_likes | Session 摘要和账号点赞，见 [账号指南](ACCOUNTS.md) |
| alembic_version | 当前 database revision，由 Alembic 管理 |

例如，图片 1 有两个 tag，memes 有一行，meme_tags 有两行。**Primary Key** 唯一标识一行，**Foreign Key** 用另一张表的 ID 建立关系。**JOIN** 按这些 ID 拼接信息。下面这条查询会让每个标签单独占一行，适合看清关联关系。

```sql
SELECT m.id, s.name AS series, mt.position, t.name AS tag
FROM public.memes m
LEFT JOIN public.series s ON s.id = m.series_id
LEFT JOIN public.meme_tags mt ON mt.meme_id = m.id
LEFT JOIN public.tags t ON t.id = mt.tag_id
WHERE m.id = 1
ORDER BY mt.position;
```

LEFT JOIN 保留缺少关联的图片。把多个标签聚合回一行、查看未打 tag 的图片、热门标签和排行榜，见 [queries.sql](queries.sql)。图片和用户各自使用独立的 ID，从 1 开始分配。事务回滚后 [PostgreSQL sequence](https://www.postgresql.org/docs/18/functions-sequence.html) 可能跳号，所以统计数量用 count(*)，避免用最大 ID 代表数量。

## 6. 在 VS Code 学习 psql

在新的 Integrated Terminal 中运行。以下路径适用于 macOS 上的 PostgreSQL 18 安装包。第一行只对当前 Terminal 生效。

```sh
export PATH="/Library/PostgreSQL/18/bin:$PATH"
pg_isready -h 127.0.0.1 -p 5432
psql -X -h 127.0.0.1 -p 5432 -U naiwa_app -d naiwa_archive -W
```

输入项目密码后，看到 `naiwa_archive=>` 表示已进入 [psql](https://www.postgresql.org/docs/18/app-psql.html)。以下反斜杠命令只在 psql 内使用。SQL 语句以分号结束。结果分页时按 q 返回，输入到一半可按 Ctrl+C 取消当前语句。

```text
\conninfo
\dt public.*
\d public.memes
SELECT count(*) FROM public.memes;
\q
```

依次是查看连接、列出表、查看表结构、统计所有图片行数、退出。退出后又回到 zsh。

## 7. 备份和排错

Phase 3.1 推荐使用 [Backup Archive 和隔离恢复](ADMIN.md#backup)。下方是手动操作方法。

备份和恢复前，请确认终端能找到 `pg_dump` 和 `pg_restore`。Windows 上可将 PostgreSQL 安装目录下的 `bin` 加入 `PATH`，然后重启 VS Code。自动备份的 `checksums.json` 统一使用正斜线，校验时也能读取旧版 Windows 使用反斜线的清单。

**备份要同时保存 database 和图片。** 停止所有写入，保留 PostgreSQL 运行。pgAdmin 中右键 naiwa_archive → Backup…，选择 Custom 格式和新的文件名，再执行 Backup。复制完整的 `storage/postgres/` 到同一备份批次。也可用 [pg_dump](https://www.postgresql.org/docs/18/app-pgdump.html)。从项目根目录的新 Terminal 执行以下命令，适用于默认媒体目录。

```sh
export PATH="/Library/PostgreSQL/18/bin:$PATH"
backup="storage/backups/pg-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$backup" &&
pg_dump -h 127.0.0.1 -U naiwa_app -d naiwa_archive -W -Fc -f "$backup/archive.dump" &&
cp -R storage/postgres "$backup/media" &&
pg_restore --list "$backup/archive.dump"
```

列表可读只能确认备份目录可以解析。恢复演练请在 pgAdmin 用管理员连接创建另一个空 database，例如 `naiwa_restore_check`，Owner 设为 `naiwa_app`。右键新库 → Restore…，选择同一批次的 Custom dump。查验条数，核对 media/original 中的文件。正常文件名是 id.extension，有 media_version 时使用 id-media_version.extension。不要在当前图库上直接演练。正式恢复时 database 与媒体目录必须匹配。

| 现象 | 检查方向 |
| --- | --- |
| connection refused | 用 pg_isready 检查本机 5432。打开 pgAdmin 本身不会启动 PostgreSQL |
| password authentication failed | 区分 postgres 管理员密码、naiwa_app 项目密码和 pgAdmin Master Password |
| relation does not exist | 核对当前 database、public 和 migration，运行 Naiwa: Database Status |
| pgAdmin 是 0，网页有 24 张图 | 检查是否在运行 API (Mock)，停止后再运行 API (PostgreSQL) |
| 旧目录有图但新库为空 | Phase 3.0 使用空库，旧 SQLite 只作备份，可用 CLI 送审，再由管理端检测水印和审核 |
| 有行但图片 404 | 检查 Database Status 的 Media 路径与 original、320、640 实际文件。小图只有原图是正常的 |
| 8000 或 8765 被占用 | 先查 VS Code 正在运行的 Tasks。用原 Terminal 的 Ctrl+C 停止对应进程，不需要换端口 |
