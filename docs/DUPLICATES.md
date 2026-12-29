# 专用查重模型 · Local adapter contract v1

目标是找出同一张梗图的压缩、截图、轻微位移等版本供人工复核。同模板不同配字的图片应作为重要的负样本。模型团队负责训练、预处理、分数转换和候选筛选。Archive 负责选择在架原图、校验调用、管理本地报告。本阶段没有自动下架、合并或写入 `similar_memes`，也不替换上传时的 SHA-256 检查。公开 HTTP API 保持不变。

## 联调

在仓库根目录的 VS Code Terminal 中运行以下命令，需已安装项目 Python 依赖和 Bun。

```sh
bun run duplicates:check -- --example
```

命令通过 [示例 adapter](duplicates/example_adapter.py) 检查三个 Mock 文件的输入和响应。固定的候选对仅用于验证协议，不代表识别结果。联调无须连接数据库，不保存报告。

模型同学可以复制这个 Python 示例到模型仓库，替换固定响应、版本号和仅限样图的判断。训练框架和权重格式由模型仓库决定。路径和版本为示例，等实际入口确定后在 Archive 根目录的本机 `.env` 中设置：

```dotenv
NAIWA_DUPLICATE_SCRIPT=../naiwa-yolo-model/scripts/duplicates_adapter.py
NAIWA_DUPLICATE_PYTHON=/absolute/path/to/model/.venv/bin/python
NAIWA_DUPLICATE_VERSION=dedupe-v1
NAIWA_DUPLICATE_TIMEOUT=1800
```

- 必填 SCRIPT 和 VERSION。SCRIPT 只指向可信本机 Python 文件。相对路径从项目根目录算起。可选 PYTHON 默认使用 Backend 的 Python，建议指向装好推理依赖的独立环境。TIMEOUT 为整个进程的秒数。
- Backend 启动一次子进程处理整批图片，工作目录为脚本所在目录。请从脚本目录定位模型权重，勿依赖 Archive 的环境变量。子进程可读本机文件，接口没有提供沙箱。
- 模型要报告实际加载的版本。更换权重、预处理、候选阈值或特征编码时请更新模型端和 Archive 配置中的版本号。
- 对接后先运行 `bun run duplicates:check`。它调用配置的脚本，使用仓库中的三张 Mock 图片和临时缓存，验证协议，不评估准确率。

## 调用协议

一次调用从 stdin 读取一个 UTF-8 JSON 对象，读到 EOF 为止。stdout 只写一个 UTF-8 JSON 对象，日志送 stderr。成功返回 exit code 0，不能完整处理则非零退出。以下请求是两张图片的示意，实际路径是绝对路径，sha256 为完整的 64 位十六进制摘要。

```json
{
  "protocol": "naiwa.duplicates.v1",
  "model_version": "dedupe-v1",
  "sample": false,
  "full": false,
  "cache_dir": "/example/cache",
  "images": [
    {"id": 25, "sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "path": "/example/original/25.jpg"},
    {"id": 103, "sha256": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", "path": "/example/original/103.png"}
  ]
}
```

- `sample` 表示联调用图。不要修改输入文件。只比较本次 images 中的图片，ID 不保证连续。
- `cache_dir` 为已建好的本机目录，按图库、脚本内容、模型版本和协议隔离。可选的特征缓存由 adapter 以图片 sha256 为键在此维护。缓存命中后也要对本次完整集合找候选。建议逐图原子写入，便于中断后继续。收到 `full=true` 时忽略旧特征并重算。
- 不要求输出 embeddings。模型自行选取需要复核的配对，返回候选列表，避免输出全量距离矩阵。

```json
{
  "protocol": "naiwa.duplicates.v1",
  "model_version": "dedupe-v1",
  "processed": [25, 103],
  "pairs": [{"a": 25, "b": 103, "score": 0.93}]
}
```

- `processed` 含每个输入整数 ID 恰好一次。没有发现疑似重复时仍需返回完整 processed 和 `pairs: []`。
- `score` 为有限数值，范围 0–1，越大表示越可能重复。分数无须是校准后的概率。每个无序对只能出现一次。Backend 统一为 a < b 并按分数降序排列。
- 响应最大 32 MiB。漏图、多图、未知字段、未知 ID、自配对、重复对、版本不匹配或无效分数会使整批失败。超时或失败返回非零，已有报告保留。

## 真实图库

```sh
bun run duplicates:scan
bun run duplicates:report
bun run duplicates:report -- --json
bun run duplicates:scan -- --full
```

扫描前核对 `bun run db:status` 的结果。扫描范围为当前 PostgreSQL 在架图片，不包含 inbox 和下架记录。少于两张时直接返回空列表。建议同一图库一次只启动一个扫描任务。

- 扫描按数据库中的 ID 和原图 SHA-256 建立快照，逐一核对文件。完全相同的快照、脚本内容和版本可复用上次报告。增图、换图或下架会触发重新调用。模型运行结束后再次核对快照，变动时拒绝发布。
- `report` 会读取当前配置、数据库和原图核对有效性，不启动模型。旧报告无效时命令失败并提示重扫。用 `--full` 绕过报告缓存，要求 adapter 重算。
- 成功时 exit code 0，配置或调用失败时非零。缺少模型不会改用推荐模型或样例数据。JSON 模式下 stdout 为上述响应，可重定向保存。
- 报告只在本机 `.naiwa-duplicates/` 下原子更新，Git 会忽略该目录。CLI 不会自动导入复核列表。已有的 dHash 提醒和画面推荐仍然独立运行。

## PR C · Local Admin 人工复核 API

仅挂载到本机 Local Admin `http://127.0.0.1:8765`。Public API 和 Demo Admin 均不提供这些操作。前端使用现有 Admin 请求封装，所有 POST 都需要 Header `X-Naiwa-Admin: 1` 和 JSON body。浏览器从同一 origin 发起请求。

**首次使用**请先暂停服务并运行 `bun run db:backup`，确认成功后用 `bun run db:migrate` 升级到 `pg_0009`，用 `bun run db:status` 核对，再启动 `bun run dev:all`。新表 `duplicate_candidates` 保存候选和复核决定。已有记录时 migration 会阻止直接降级，避免丢失人工决定。

### 扫描任务

| Method | Path | 请求和结果 |
| --- | --- | --- |
| POST | `/duplicates/scan` | `{}` 或 `{"mode":"auto"}`。默认复用有效缓存，否则启动模型。返回 202 和任务对象 |
| GET | `/duplicates/scan` | 返回本进程最近的任务，建议每秒轮询一次 |
| POST | `/duplicates/scan/stop` | `{"id":"启动时返回的任务 ID"}`。仅对当前 running 或 stopping 任务有效 |

可将 mode 设为 `full` 强制重算，或设为 `report` 仅导入 CLI 已生成的有效报告。三种模式都需要本机模型配置以核对版本。浏览器不能指定 Python、脚本、图库路径或上传任意结果。只运行 CLI 不会写入复核表。

```json
{
  "id": "dd57cf1099d54cbcac61f04b80caad44",
  "state": "done",
  "processed": 14,
  "pairs": 3,
  "cached": true,
  "error": null
}
```

- `idle → running → publishing → done` 表示读取或推理、写入候选、完成。模型整批返回，processed 和 pairs 是整批数量，运行时可能为 null。pairs 包括已复核的候选，待复核数以列表 total 为准。
- `running → stopping → stopped` 表示取消。进入 publishing 后不能取消。模型未配置时启动返回 503，同一个 Admin 进程不能同时启动两个任务，重复启动或过期的停止请求返回 409。
- 推理错误、超时、过期报告或扫描中换图时任务可进入 `failed`，检查 error。失败或取消时不会用半份结果覆盖复核表。后台关闭后任务状态清空，已提交的复核决定保留。
- 模型与 CLI 共用本地报告目录。建议同一时间只从一个入口运行扫描。

### 候选和决定

| Method | Path | 功能 |
| --- | --- | --- |
| GET | `/duplicates?status=pending&limit=30&offset=0` | 返回 `{"total": 0, "items": []}` 结构，按 score 降序、候选 ID 升序。limit 为 1–100 |
| GET | `/duplicates/{id}` | 返回单条候选，已过期或不存在返回 404 |
| POST | `/duplicates/{id}/dismiss` | 标记为非重复，状态为 dismissed |
| POST | `/duplicates/{id}/defer` | 稍后再看，状态为 deferred |
| POST | `/duplicates/{id}/confirm` | 只记录确认为重复，状态为 confirmed。图片和点赞保持原状 |
| POST | `/duplicates/{id}/reopen` | 重新放回 pending，清空 reviewed_at |

列表 status 还可选 `all`、`dismissed`、`deferred`、`confirmed`。每项有 `id`、`revision`、`status`、`model_version`、`score`、`detected_at`、`reviewed_at`、`a`、`b`。id 是候选 ID，a 和 b 是与 `GET /library` 一致的图片对象。用各自的图片 ID 请求 `GET /library/{id}/image?size=320` 或 `size=original`。

复核 POST 一律提交从候选读取的 `{"revision":"当前版本令牌"}`，成功返回更新后的完整候选。其他窗口先提交、重新扫描、换图或下架后，过期操作返回 409。刷新列表后再决定，避免自动重放。错误参数返回 422，缺少管理 Header 或跨站写请求返回 403。

两个图片 ID 及其各自的 SHA-256 共同标识一对内容。再次扫描保留相同内容的人工决定。最新扫描没有返回的候选不在列表中显示，历史决定仍保留。换图后相同 ID 的新内容需要重新判断。任一图片下架时隐藏该对。确认重复后还需单独调用 [Meme Merge API](MERGES.md)，先预览再执行。
