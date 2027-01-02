# GIF 媒体约定 · Phase 5.2A

GIF 仅用于管理员导入与人工审核，沿用 memes 的 ID、NW 编号和可见性。公开投稿、头像、爬虫和模型设备保留原有入口规则。GIF 只做原始字节的 SHA-256 精确查重，不送入相似度、自动修复、去水印或模型建议流程。

## 读取约定

以编号 3001、200×200 合成样本为例，省略版本后缀，D 为原件 SHA-256。Local 按数据库的媒体 owner 及版本读文件。R2 由 API 验证可见性后提供私有对象键，Worker 再查缓存或读取对象。

| 格式 | size | 本地 | R2 | MIME |
|---|---|---|---|---|
| JPEG | original / 320 / 640 | original/3001.jpg | archive/D/original.jpg | image/jpeg |
| PNG | original / 320 / 640 | original/3001.png | archive/D/original.png | image/png |
| GIF | original | original/3001.gif | archive/D/original.gif | image/gif |
| GIF | 320 | 320/3001.png | archive/D/320.png | image/png |
| GIF | 640 | 640/3001.png | archive/D/640.png | image/png |

静态图仅当长边超出请求尺寸时才单独生成预览，同后缀。GIF 必须有两份首帧静态 PNG，长边等比缩小、不放大。缺失封面时禁止回退为动图。下载原件用 `GET /api/v1/memes/3001/image?download=true`。

Worker 在源站确认可见性后才可读缓存。对 PNG 预览（包括复用的静态小图原件），缓存命中和 R2 回源都要核对 8 字节 PNG 签名。遇到坏缓存会丢弃并重新读取，桶中对象仍错误时返回 502，缺对象时返回 503。修好同一对象后可重试。签名校验不能证明 PNG 像素完整或排除 APNG，入库、发布和恢复仍需在后端验证。

## 共享接口

- 媒体内核使用 `app.services.media.DecodedImage`（extension、image、frame_count、duration_ms）。`app.services.gif.decode_gif(raw)` 验证所有帧并交付首帧，调用方关闭 image。图库通过 `ingest.decode_archive(raw)` 分流，原 `ingest.decode` 保持仅静态。`ingest.prepare` 仍返回记录和按 size 存放的 bytes。
- `ArchiveItem.media_file(size)` 调用 `resolve_media` 决定实际 size、extension、mime，`media_key` 与 `r2_key` 使用同一结果。文件名不得靠调用方猜测。
- `pg_0020` 增加帧数和单轮声明时长。静态图片默认 1 帧、时长 null。GIF 延时缺失或为零按 0 计，不乘循环次数，也不代表浏览器实播时长。单帧 GIF 仍按格式筛选，animated 为 false。
- `GET /api/v1/memes?media_type=gif` 可改用 `static`，省略时包含两者。媒体字段示例如下，旧响应缺失时客户端按静态处理。分类保留 covers 编号，用可选的 gif_ids 标明其中的 GIF。待审图片沿用 digest 与 thumbnail 入口，增加 media_type 标识。

```json
{"media_type":"gif","animated":true,"frame_count":2,"duration_ms":160}
```

测试共用 `tests.gif_samples.gif_bytes()`，默认 200×200、透明、两帧，每帧 80 ms。

GIF89a 纯文本扩展必须有 12 字节头。它消耗自己的图形控制扩展，声明的延时计入单轮上限，透明色不会传给下一张图。帧数只统计图像块，封面取第一张图的画布，不渲染文本。列表查询一次加载后缀、帧数和时长，列表与详情共用媒体字段。静态响应仍省略这些字段。

## 导入与浏览

1. 管理员在 **图片** 或 **审核** 页选择文件、拖放图片或导入第一层文件夹，也可用[批量送审](IMPORT.md)。按实际内容解码，声明类型、已知后缀与 GIF 冲突时拒绝该文件。无扩展名或 `.img` 可按内容识别。每个 GIF 须同时满足 **10 MiB、长边 1920 px、300 帧、单轮 30,000 ms、累计 100,000,000 像素**。累计值按逻辑画布宽 × 高 × 帧数计算，局部更新也占一整个画布。每进程最多两个 GIF 并行解码。
2. 缩略图取首帧合成后的完整画面。待审列表使用 `?thumbnail=true` 的 192 px 以内静态 PNG。管理员点 **播放 GIF** 检查原件，可改名、选标签和合集、退回或通过。单帧 GIF 可点 **查看 GIF 原图**。相同原件只收录一次。文件名相同、字节不同的两张图可分别处理。失败后按文件名核对，重试保留已成功的结果。批量审核沿用现有查重和确认规则。
3. 已通过的图片共用 NW 编号。探索、分类、排行可切换 **全部 / 静态图 / GIF**。换格式从第一页重新取，返回时保留格式和列表位置。收藏状态沿用 **已点赞**。列表和相关推荐只请求预览，单张详情由浏览器按原文件的延时和循环播放。开启系统“减少动态效果”时需手动播放。停止回到静态封面。复制或分享的是封面，**保存原图** 才保留 GIF。
4. 换图保留编号，更新媒体属性、版本和实际对象。人工合并和撤销保留媒体归属。下架后公开入口重新验证可见性，已缓存的私有对象不能绕过源站。下架无法收回访客已下载的副本。小尺寸 JPEG、PNG 沿用原件复用和原 URL。

### 异常文件与换图

- 同一摘要有多份文件时，先按已入库、待审、已退回区分状态。待审组优先使用后缀与内容匹配的副本。例如同一份 PNG 存成 `0.gif` 和 `1.png` 时，预览、手审和模型队列都使用 `1.png`。只有错后缀副本时可直接退回，也可重新上传或批量导入正确文件。已入库或只在退回区的文件仍按摘要去重。
- 上传超限 GIF 返回 413。直接放入 Inbox 的超限 GIF 仅分块计算文件摘要，用于人工退回，移动前再次核对。不会尝试解码、收录或送入模型。真实读取故障仍会让扫描标记为不完整，无法确认的请求稍后重试。即使只有一帧，APNG 也不参与自动修复。
- 详情确认前只读已知记录的封面。较早的列表请求迟到时不能覆盖已确认的媒体属性。格式改变会使两类筛选的计数和游标失效，返回时按原浏览深度重新取图。
- 新客户端用 `X-Naiwa-Media-Revision: 1` [请求媒体版本](API.md#将图片请求绑定到读取时的文件)。`media_revision` 绑定编号、实际原件文件名和内容摘要。无 `media_version` 的旧数据同样适用。请求图片时用同一记录的 `revision`，避免按旧的静态图信息自动取到新 GIF。服务端先检查可见性，再用同一次查询的记录验证版本和选取文件。过期返回 409，不读取新对象。不能去掉版本重试原图。
- 详情图片加载失败时复查一次最新详情，仍失败则让用户手动重试。静态图换成 GIF 后，开启减少动态效果时继续显示封面，用户点击播放后才加载 GIF。相同尺寸、帧数和时长的 GIF 互换也会更换封面地址。发布时须先更新 API、Worker，再更新客户端。没有版本信息的旧客户端或旧服务不具备跨请求的换图保护。
- [实时探索索引](EXPLORE-LAYOUT.md#混合图库中的-gif)和图墙排版都忽略含 GIF 的相似关系。GIF 仍计入普通列表总数和游标。单模型重建、双模型回填、恢复和撤销合并只对静态图准备特征。空库和纯 GIF 图库不启动模型。静态图上架沿用已配置的探索特征要求，人工审核照常可跳过建议模型。
- 没有现代浏览器接口时进入轻量版，仍可筛选、播放、停止和保存。旧浏览器提交修复结果时也必须带上 `restored`，手动换图保留 `name`。后台图库原有的 `v` 值是文件摘要，换图后用旧摘要读封面或原图会返回 409，须刷新预览。公开接口仍兼容旧的 `v` 缓存参数，只有 `revision` 用于核对公开媒体版本。

## 备份与恢复

- [Full Backup](ADMIN.md#backup) 同批保存数据库、媒体和 Inbox。离线演练必须使用独立空目录与独立数据库。原件逐字节核对 SHA-256、长度、宽高、帧数和单轮时长，封面核对 PNG 校验和、实际像素和尺寸。再比对编号、标签、合集、点赞关联、可见性和合并状态。损坏或缺失的必要文件阻止通过。独立预览没有持久化内容摘要，不能仅靠尺寸和格式证明它来自某张原图。
- Full Restore 按备份时的 revision 核对。旧包不查询新列，旧 Inbox 清单不把曾忽略的 GIF 计入队列。新 Inbox-only 的 `verification.version` 为 3，完整包沿用逐表指纹的既有版本。旧版静态图库导出工具不会迁移 GIF，检测到 GIF 会中止。禁止删除原件来绕过检查。
- 验证恢复时保留所有文件的摘要校验，按实际审核状态选择副本。待审 GIF 损坏或超限会阻止通过，即使改成 `.jpg`。仅在退回区的无效 GIF 保留原件并报告 `corrupt_rejected_inbox_gif` 警告。隐藏文件、无关子目录或错后缀待审副本不会让云端初始化误判有效种子已存在。
- 云端快照另存数据库导出、原件、人工合并保留项、可识别的换图历史、头像和 Inbox。不要用空桶替代历史备份。仅靠当前数据库和 R2 不能找回无数据库引用的历次换图。冷启动按摘要核对本地或私有桶的 GIF 原件，核实元数据后重建两份静态 PNG。重放 Inbox 种子时保留同名文件和已退回副本。
- 云端恢复先在隔离库比对快照、摘要和可见性。导出不含原授权，另行复核运行角色、所有者、RLS 与 grants。核验每个在架 GIF 的三个私有对象。已有 `staged=true` 的任务不会重新上传原件，`initial_sync.sql` 也会跳过已在队列的编号。若桶缺原件，先找回并校验可信原件，由维护者在停止写入期间仅对匹配当前摘要的条目重新入队或置 `staged=false`，再依次暂存原件、发布预览。缺封面且没有待处理任务时需补入队。核对实际对象和下载，空队列本身不能证明完整。

## 本地复现

在 VS Code Terminal 使用单独的干净 checkout，确保无 `.env`、真实图库挂载或云端连接变量。以下示例用 Bash、Python 3.11 隔离虚拟环境与 Node 24。从仓库根目录执行。浏览器依赖、构建和截图选项见 [Frontend](../frontend/README.md#gif-预览与本地验证)。

```bash
python -m pip install -r backend/requirements-dev.txt playwright==1.56.0
npm --prefix frontend ci
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run build:admin
python -m playwright install chromium
export NAIWA_TEST_POSTGRES=0
export NAIWA_LIGHT_MODELS=""
export GIF_UI_PROOF="$(mktemp -d)"
python -m pytest -q frontend/tests/browser/gif_support.py frontend/tests/browser/gif_roundtrip.py frontend/tests/browser/gif_lite.py
python -m pytest -q deploy/cloud/tests
(cd backend && python -m pytest -q tests/test_gif_*.py tests/test_explore_*.py tests/test_find_similar.py tests/test_publish_r2.py tests/test_admin_health.py)
(cd backend && python -m benchmarks.gif_media)
```

三个浏览器脚本均加载构建产物的 `/preload.js`，截图与 Network JSON 只写到指定目录。

- `gif_support.py` 用合成响应验证乱序、双向换图、多页返回、播放偏好、失败重试和保存。
- `gif_roundtrip.py` 用本机 Admin 与公开 API、临时 SQLite 以及同一批透明 GIF 和 JPEG，核对手审、手机筛选、下载和下架。它还暂扣静态原图请求，在同一编号换入 GIF 后放行，并核对两张同规格 GIF 更换前后列表、详情、停止和返回时的实际像素。
- `gif_lite.py` 模拟缺少 ResizeObserver、URLSearchParams.size 和新版 MediaQueryList 监听接口，验证轻量版筛选、翻页与播放。

手动查看时，在干净的 checkout 从根目录运行 `python -m uvicorn --app-dir backend frontend.demo.library:create_gif_demo_app --factory --host 127.0.0.1 --port 8000`，另开终端运行 `npm --prefix frontend run dev`，打开 `http://127.0.0.1:5173/explore?media_type=gif`。示例数据随进程清除。

仅在 POSIX 机器上，确认 PostgreSQL 的 `initdb`、`pg_ctl`、`pg_config`、`pg_dump` 与 `pg_restore` 指向同一版本后运行以下专项。选中的测试通过 `local_postgres` 创建临时 cluster，仅监听私有 Unix socket。全量 PostgreSQL 测试还须为其他测试单独准备隔离数据库，不能只改环境开关后直接运行。

```bash
(cd backend && NAIWA_TEST_POSTGRES=1 python -m pytest -q -rs tests/test_gif_restore.py -k 'full or legacy_database')
```

## 人工发布与回退

1. 人工审核受保护路径 `backend/migrations/` 和 `deploy/`。合入 main 可能触发构建或发布，先协调维护窗口与[发布镜像](CLOUD_RELEASE.md)，保留现有发布保护。先核验旧版可恢复备份，暂停导入、审核写入和后台发布任务。
2. 在备份副本演练，确认现有 Alembic head 为 `pg_0019`，按正常流程执行 `pg_0020_gif_media.py`。若已有同号迁移，先核对迁移历史和真实表结构，不得只看版本号。存量云库由管理员复核并执行 [03_admin_health.sql](../deploy/database/03_admin_health.sql)，补齐 Publisher 两列只读权限，再跑 [verify.sql](../deploy/database/verify.sql) 和 [Schema Audit](SCHEMA_AUDIT.md)。存量环境不要重跑角色和 schema 初始化。
3. 更新 API、Worker、两阶段 Publisher、后台读取端、备份、恢复及前端。先用隔离样本确认旧图、静态小图、游客与登录状态、下载、下架、私有桶访问控制和恢复，再允许管理员写入首张 GIF。没有新增独立的发布开关，维护窗口内须由运维控制写入口。
4. 出现故障先停新导入和替换，保存数据库、Inbox、媒体、历史、对象和队列。已有 GIF 记录或合并快照时 migration 会拒绝降级。修复或恢复兼容 GIF 的读写及备份服务，禁止把旧代码直接指向已有 GIF 的库。确需回到上线前时，由维护者在另一环境恢复同批次库和媒体，评估后续新增数据，再决定是否切换。另行核对未入库文件及无数据库引用的历史，数据库降级检查无法覆盖这些目录。
