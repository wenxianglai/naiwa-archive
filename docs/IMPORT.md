# Phase 1 · SQLite 与 batch import

供图库维护者本地使用。此阶段只负责入库。FastAPI 仍使用 Phase 0 Mock，导入真实图片不会改变前端联调结果。没有公开 upload endpoint。

## 1. 先在临时图库试跑

在项目根目录按 [README](../README.md) 准备 Python 3.11 virtual environment。下面的命令在一个临时目录创建独立的 SQLite database、原图和 thumbnail，重复运行最后一条 import 命令不会增加记录数。

```sh
source .venv/bin/activate
cd backend
(
  export NAIWA_STORAGE="$(mktemp -d)"
  echo "$NAIWA_STORAGE"
  python -m alembic upgrade head
  python -m scripts.import_images ../docs/mock/images --tag 经典 --dry-run
  python -m scripts.import_images ../docs/mock/images --tag 经典
  python -m scripts.import_images ../docs/mock/images --tag 经典
)
```

预期先得到 24 条 ready，再得到 24 条 imported，最后得到 24 条 duplicate。括号内的环境变量只在本次试跑生效。临时目录保留以便检查。请将样例和正式数据分开。

## 2. 导入正式图片

保持在 `backend/`。默认根目录是项目内的 `storage/`。若需改到其他位置，请在 migration 和 import 前设置同一个绝对路径 `NAIWA_STORAGE`。以下示例将输入目录设为 `~/Pictures/naiwa-inbox`，请按实际位置调整。

```sh
python -m alembic upgrade head
python -m alembic current
python -m scripts.import_images "$HOME/Pictures/naiwa-inbox" --dry-run
python -m scripts.import_images "$HOME/Pictures/naiwa-inbox"
```

- 仅处理输入目录的第一层普通文件，跳过隐藏项、子目录和 symlink。输入目录不能放在 storage 内。不会修改源文件。
- 按自然顺序处理文件名，例如 2.png 先于 10.png。只给成功写入的档案分配 ID，从 1 开始，删除后不复用。
- 通过内容识别 JPEG 和静态 PNG，包括实际内容符合要求的 .img 和无扩展名文件。GIF、APNG 动画、损坏或无法识别的图片会报错。保留原图的全部字节和 metadata，正式公开前请检查敏感信息。
- SHA-256 完全相同则跳过，保留已有 ID、标签和系列。压缩、改图或更改 metadata 后可能得到不同文件。相同 ID 的已有文件不会被覆盖。
- `--dry-run` 需要已经初始化的 database。验证格式、解码、预览生成和去重，不写入图片或记录，不预留 ID，也不保证正式写入时的空间及权限。

## 3. 标签与系列

默认 `tag=[]`、`series=null`、`likes=0`。可重复传 `--tag` 设置整批默认标签。不同图片使用不同标签时可附加一个 UTF-8 JSON manifest，以完整文件名作为 key。

```json
{
  "2.png": {"tag": ["经典", "大笑"], "series": "黑板前"},
  "10.img": {"tag": [], "series": null}
}
```

```sh
python -m scripts.import_images "$HOME/Pictures/naiwa-inbox" \
  --tag 经典 --tag 艺术 --series 画廊 \
  --manifest "$HOME/Pictures/naiwa-inbox/manifest.json" --dry-run
```

确认无误后去掉 `--dry-run`。指定的 manifest 文件本身会跳过。每项只覆盖明确提供的字段，省略的字段继承整批默认值。标签去除首尾空白并去重，单项和系列名长度为 1–40 字符。未知文件名、非法字段或空标签会在开始写入前拒绝整个 manifest。

## 4. 检查结果与恢复

每个文件输出一行 JSON，最后一行为 summary。建议将日志放在输入目录外。处理重复文件属于成功。

```json
{"file":"2.png","status":"imported","id":1}
{"file":"10.img","status":"duplicate","id":1}
{"summary":{"imported":1,"duplicate":1},"total":2}
```

| Exit code | 含义 |
| --- | --- |
| 0 | 处理完成，含 dry-run 和重复文件 |
| 1 | 有文件失败，其他成功项已保留。按 error 行排查并重跑 |
| 2 | 参数、配置或 database 错误，停止导入。检查路径、manifest 和 migration |

`storage/archive.sqlite3` 保存四个业务字段和内部 metadata（SHA-256、扩展名、显示宽高）。`original/{id}.jpg` 或 `.png` 保留原始字节。按 EXIF 方向计算显示尺寸，仅当最长边超过 320 或 640 px 时，才在对应子目录生成等比 thumbnail。使用 `ArchiveItem.media_key(size)` 定位应返回的文件。无需为小图复制文件。

每张图使用独立 transaction。普通写入异常会 rollback 并清理本次新建的文件。强制结束进程或断电仍可能留下孤立文件。出现文件冲突时请先核对 database 和备份，不要直接覆盖。备份时停止写入并一起保存整个 storage 目录。正式图库和 database 不进入 Git。
