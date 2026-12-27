# Phase 3.1 · PostgreSQL 与 Batch Import

本工具与真实 API、Local Admin 共享 database 和媒体目录。不开放公开 upload endpoint。

## 1. 先检查目标

按 [PostgreSQL 指南](POSTGRES.md) 初始化本机 database。在项目根目录的 VS Code Terminal 执行以下命令。

```sh
source .venv/bin/activate
cd backend
python -m alembic upgrade head
python -m scripts.db_status
```

## 2. 导入正式图片

[![每张图先查重再解码。试运行到此结束，正式导入在加锁后再查一次，只有新图才写入图库。](diagrams/import.svg)](diagrams/import.svg)

看到 `ready` 表示试运行通过，图片还没入库。正式导入时，工具会在写入前再次查重，防止其他任务刚刚导入了同一张图。已有图片返回 `duplicate`，成功写入的新图返回 `imported`，处理失败则记录 `error`。

保持在 `backend/`。默认媒体目录是项目内的 `storage/postgres/`。以下示例将输入目录设为 `~/Pictures/naiwa-inbox`，请按实际位置调整。

```sh
python -m scripts.import_images "$HOME/Pictures/naiwa-inbox" --dry-run
python -m scripts.import_images "$HOME/Pictures/naiwa-inbox"
```

- 仅处理输入目录的第一层普通文件，跳过隐藏项、子目录和 symlink。输入目录不能放在当前媒体目录（默认 storage/postgres/）内。不会修改源文件。
- 按自然顺序处理文件名，例如 2.png 先于 10.png。ID 从 1 开始递增，删除后不复用。写入失败回滚时可能跳号。
- 通过内容识别 JPEG 和静态 PNG，包括实际内容符合要求的 .img 和无扩展名文件。GIF、APNG 动画、损坏或无法识别的图片会报错。保留原图的全部字节和 metadata，正式公开前请检查敏感信息。
- SHA-256 完全相同则跳过，保留已有 ID、名称、标签和系列。压缩、改图或更改 metadata 后可能得到不同文件。相同 ID 的已有文件不会被覆盖。
- `--dry-run` 需要已经初始化的 database。验证格式、解码、预览生成和去重，不写入图片或记录，不预留 ID，也不保证正式写入时的空间及权限。

## 3. 名称、标签与系列

默认 `name=null`、`tag=[]`、`series=null`、`likes=0`。可重复传 `--tag` 设置整批默认标签。不同图片使用不同标签时可附加一个 UTF-8 JSON manifest，以完整文件名作为 key。

```json
{
  "2.png": {"name": "捧腹大笑的奶蛙", "tag": ["经典", "大笑"], "series": "黑板前"},
  "10.img": {"tag": [], "series": null}
}
```

```sh
python -m scripts.import_images "$HOME/Pictures/naiwa-inbox" \
  --tag 经典 --tag 艺术 --series 画廊 \
  --manifest "$HOME/Pictures/naiwa-inbox/manifest.json" --dry-run
```

确认无误后去掉 `--dry-run`。指定的 manifest 文件本身会跳过。每项只覆盖明确提供的字段，省略的字段继承整批默认值。图片名称可重复，去首尾空白后为 1–40 个字符，未命名用 null 或省略 name。文件名只用于匹配，不会自动公开为名称。标签去除首尾空白并去重，单项和系列名长度为 1–40 字符。未知文件名、非法字段或空标签会在开始写入前拒绝整个 manifest。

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

PostgreSQL 的 memes、series、tags 和 meme_tags 保存业务字段和内部 metadata（SHA-256、扩展名、文件大小、显示宽高）。`original/{id}.jpg` 或 `.png` 保留原始字节。按 EXIF 方向计算显示尺寸，仅当最长边超过 320 或 640 px 时，才在对应子目录生成等比 thumbnail。使用 `ArchiveItem.media_key(size)` 定位应返回的文件。无需为小图复制文件。

每张图使用独立 transaction。Ctrl+C 中断后直接重跑同一命令，已提交的图片按 hash 跳过。文件写入阶段出错只清理本次新建的文件。提交一旦开始，即使结果不确定也不会删除刚写好的图片。强制结束或断电可能留下孤立文件。已有同名文件时新图使用 `{id}-{media_version}.{ext}`，保留原文件，不阻塞后续导入。替换图片也使用这个格式。读取请使用图片 API。回收站里的图片仍参与去重，需从回收站恢复。备份时停止写入，保存 PostgreSQL dump 和完整媒体目录。正式图库和 database 不进入 Git。

<a id="similar"></a>

## 5. 更新相关奶蛙

[naiwa-yolo-model](https://github.com/JunWeiLi233/naiwa-yolo-model) 的模型比较图片长什么样，给每张图片找出最像的 24 张，存进 `similar_memes`。网站的相关奶蛙从那里读。不运行也可以，那时按系列和标签找。

只有第一次要准备。安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)，再把模型放在项目文件夹的旁边，大约 350 MB。Mac 要有 Apple 芯片和 macOS 14 以上。以下命令都从项目根目录执行。

```sh
git clone --depth 1 https://github.com/JunWeiLi233/naiwa-yolo-model ../naiwa-yolo-model
```

每次收录一批新图片或替换原图后，在项目根目录运行以下命令。

```sh
uv run backend/scripts/find_similar.py
```

- 第一次会下载 PyTorch。它在单独的环境里，后端不需要它。
- 脚本把图片特征缓存在 `inbox/.similar.db`。下次运行时，只为未缓存的图片计算特征。
- 结果会替换上一次的。这时网站照常能用。按 Ctrl+C 停下以后，再运行一次就接着看。
- Exit code 0 表示完成。1 表示有原图打不开，那些图片还是按系列和标签找。2 表示没有完成，上一次的结果还在，请按提示处理。例如没有模型、原图一张也打不开，或者 database 有问题。
