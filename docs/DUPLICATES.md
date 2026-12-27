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
- 报告只在本机 `.naiwa-duplicates/` 下原子更新，Git 会忽略该目录。当前没有新增 PostgreSQL Table 或 Local Admin 审核操作。已有的 dHash 提醒和画面推荐仍然独立运行。
