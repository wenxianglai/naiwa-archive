# 批量送审图片

脚本只把新图复制到项目的 `inbox/`，不会分配图库编号、写入正式图片或发布。已有检测报告也不能代替管理员审核。

## 1. 先检查目标

按 [PostgreSQL 指南](POSTGRES.md) 初始化本机数据库。在项目根目录运行 `bun run db:status`，确认连接的是目标图库。进入 `backend/` 并使用项目的 Python 环境。

## 2. 送审与发布

先试运行，再去掉 `--dry-run` 送审。示例路径换成自己的输入目录。

```sh
python -m scripts.import_images "$HOME/Pictures/naiwa-inbox" --dry-run
python -m scripts.import_images "$HOME/Pictures/naiwa-inbox"
```

1. 脚本按文件名自然顺序读取第一层普通文件，跳过隐藏项、子目录和符号链接。输入目录放在媒体目录外。按实际内容识别静态 JPEG、PNG 和 GIF，也支持无扩展名或 `.img`。已知图片或视频后缀与 GIF 内容冲突时报告该文件的错误。源文件保持原样。
2. 按 SHA-256 与图库、待审和已退回文件查重。相同内容只送审一次，不覆盖同名文件。若待审组中只有 GIF 后缀与内容冲突的副本，可用正确文件补入同一组。已入库或仅在退回区的摘要仍跳过。已在 `inbox/` 的图片可直接到管理端审核。
3. [GIF](GIF.md) 保留原始字节，只做精确查重和人工审核，不生成模型建议或修复图。静态图如需本机修复预览，可在[管理端审核页](ADMIN.md#去水印高清)点 **去水印高清** 或 **检测并修复本组**。也可以[离线检测](ADMIN.md#只筛选不生成预览)。脚本不会自动通过或退回。
4. 管理员核对图片、来源、隐私信息和标注后，选择单张或批量通过。即使未检测或收到水印提示，也能人工通过原图。选择修复图时须单独核对当前预览。通过后才会分配编号、生成缩略图并在网站展示。

## 3. 名称、标签与系列

送审时显式提供的标注保存在 `inbox/.drafts/<摘要>.json`。审核页优先采用当前浏览器的编辑草稿，未指定的字段可使用文件名或模型建议。可重复传 `--tag` 设置整批默认标签。不同图片使用不同标签时可附加一个 UTF-8 JSON manifest，以完整文件名作为 key。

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

确认无误后去掉 `--dry-run`。指定的 manifest 文件本身会跳过。每项只覆盖明确提供的字段，省略的字段继承整批默认值。图片名称可重复，去首尾空白后为 1–40 个字符，未命名用 null 或省略 name。请在通过前核对预填名称。标签去除首尾空白并去重，单项和系列名长度为 1–40 字符。未知文件名、非法字段或空标签会在开始写入前拒绝整个 manifest。

## 4. 检查结果与恢复

每个文件输出一行 JSON，最后一行是汇总。试运行的 `ready` 表示格式和查重通过，未写入文件。正式送审的 `queued` 表示已加入队列。`duplicate` 表示已存在，`error` 表示处理失败。

```json
{"summary":{"queued":1,"duplicate":1},"total":2}
```

退出码 0 表示处理完成，1 表示部分文件失败，2 表示参数、配置或数据库错误。中断后重新运行同一命令即可，已入队的内容会跳过。保留源文件和待审草稿，定期备份数据库和媒体目录。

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
