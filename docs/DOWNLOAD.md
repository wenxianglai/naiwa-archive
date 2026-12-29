# 批量下载原图

## 在后台下载到待审核

输入独立关键词 `奶龙`（如 `奶龙 大笑`）时，可勾选 **同时查找 Nailong 合集**。后台会补充奶蛙 Hub 收录的 nailong-memes 和 nailongnaiwa 合集图片，仍需匹配其余关键词。合集里也有奶蛙，补充结果排在直接匹配之后，默认不勾选。

1. 打开[本机后台](ADMIN.md)的 **审核** 页，按 **爬虫**。
2. 输入 `奶蛙` 同时搜索奶蛙 Hub、[奶蛙壁纸库](https://github.com/Nailong-Studio/NaiWa-Wallpaper) 和本机跨站候选。可单选图源，或用 `奶蛙 竖屏`、`奶蛙 壁纸`、`心情=开心` 等缩小范围。粘贴奶蛙 Hub 的公开分类、搜索或详情页链接时，只查对应页面。
3. 可选图片短边下限，再按 **预览下载列表**。静态 JPEG、PNG、WebP 去重后按短边从大到小排列，尺寸未知的图片只在不限尺寸时出现。点 **原页** 查看内容。每页默认 10 张，最多 100 张。只下载当前页选中的图片，翻页会重置选择。
4. 确认下载后，后台逐张核对原件大小、SHA-256 和已知尺寸，把新图片放进当前图库的待审核目录。已在队列、已退回或已入库的图片会跳过。中途失败时，已经加入的图片会保留。
5. 核对预填的标题、内容和授权，再按 **通过** 发布。正式后台默认把来源记录保存在 `inbox/.sources/`，按图片的 SHA-256 查找。示例后台只写临时目录。

选择 **全部图源** 时，如果某个图源超时或索引损坏，预览会标出不可用的图源，其他结果仍可勾选。单选图源、粘贴 Hub 链接或所有图源都失败时，预览会显示错误。

新图的宽和高都超过已有的最大相似图时，后台会列出两张图的尺寸。选 **保留大图** 会另加一张待审图，原图不变。选 **跳过大图** 后，只要原图还在，预览就会隐藏这张大图。关闭选择窗口会中止本批下载，保留已下载的图片，下次仍可选择。

后台会把通过校验的静态 WebP 无损转为 PNG。来源记录的 `original_sha256` 对应 WebP，`sha256` 对应入队的 PNG。动画、超过 2500 万像素或转码后超过 25 MiB 的 WebP 不会入队。同一画面的不同编码可能仍会同时出现。

壁纸库使用[固定版本的公开清单](https://github.com/Nailong-Studio/NaiWa-Wallpaper/blob/9956f5555b63c643c56f14cfa60f3f5521b7149d/desktop/assets/wallpapers/list.json)。`backend/scripts/wallpapers.jsonl` 记录逐张读取的实际宽高、字节数和 SHA-256。更新时要同时修改 `wallpapers.py` 的版本号并重新核对原件，不直接采用清单标称尺寸。

## 跨站采集高清图

启动后台或刷新页面都不会自动采集。在 **审核 → 爬虫** 里把关键词来源切到 **跨站采集**，点击 **采集一轮** 才会开始。每轮从 15 个内置来源发现链接，轮流检查最多 30 个原件。采集期间可以查看进度或点击 **停止采集**。

- TapTap 和 233 乐园从奶蛙主题帖的正文和相册提取图片，保留发帖账号。机核从相关文章提取原尺寸封面。Teapawt 从奶蛙讨论串的公开回复提取静态原图，按页面提供的链接翻页。转发者未必是作者，署名留空。讨论中可能混有无关图片，入队前请看图确认。
- B 站只读相关作品的公开静态封面，保留原视频页和作者。GitHub 按奶蛙壁纸和表情包搜索新仓库，按提交版本定位文件，跳过没有更新的仓库。
- 其余来源包括梗图网、奶蛙导航站、Steam 创意工坊、MemeCub、MemeBako、naiwa.meme、milkyfrog.vip、奶蛙宇宙和 Pixiv 安全搜索。

只查社区帖子时可用 `--source taptap --source leyuan --source gcores --source teapawt`。也可以用 `--seed` 指定另一个公开帖子。继续翻同一讨论串时，关闭“只采集新站点”，保留已有的采集缓存。

勾选 **只采集新站点** 或使用命令行 `--new-sites`，即可跳过以前检查过原图的网站。每轮开始时从本机采集缓存和待审目录的来源记录提取原页、图片主机名，忽略开头的 `www.`。旧站队列会保留，不占用本轮下载额度。共用图片主机的网站也可能被跳过。此选项只影响采集，预览仍显示全部候选。想继续下载同一站的剩余图片时取消勾选。

Steam 和 Pixiv 每轮刷新第一页，再从上次停下的页码继续查找旧作品。默认每轮各查两页，到末页后下一轮从头开始。后台会显示待抓取、重复、尺寸不足、不支持和失败的数量及最近一次图片抓取错误。

按 **预览下载列表** 查看缓存。可以留空或按标题、作者和来源域名筛选。跨站图片默认不勾选，手动选中并确认后才进入待审核。停止采集会保留已保存的候选，当前网络请求可能需要等到超时。缓存数量包含已加入待审的图片，预览会排除已知重复项。来源标注不代表已获授权，发布前请核对原页、作者和使用条件。

### 可选的奶蛙视觉识别

跨站采集会在检查格式、尺寸和重复图片后读取图片内容，区分奶蛙及其二创与普通奶龙。启用时，后台和命令行共用当前媒体根目录下的 `crawl/naiwa-vision.json` 和同名 `.onnx`。请在后台环境另装 `backend/requirements-vision.txt`，只使用可信的本机模型。模型文件、原图、标注和训练报告不随代码分发。

- 默认找不到 JSON 时沿用原采集流程。模型已配置但损坏、缺少依赖或摘要不符时停止采集。可用 `--vision-model 路径.json` 指定模型，或用 `--no-vision` 临时关闭。
- 低于阈值的原图标为“视觉隔离”，仅保存链接、摘要、分数等记录。推理出错标为“识别失败”。两者都不会进入候选。用 `python -m scripts.crawl_web --report` 看统计及最近分数。更换模型后可用 `python -m scripts.crawl_web --retry-vision --limit 30` 重新下载并检查这些链接。
- 此步骤只影响新采集的跨站原图。已有候选、待审核和已发布图片保持原样。直接下载 Hub 和壁纸库图片不经过此步骤。二分类分数不能证明无关内容一定会被过滤，仍需人工核对。

#### 在本机训练

在 `backend/` 下使用独立 Python 环境，安装 `requirements-vision-train.txt`。首次从本机 SigLIP 2 Base Patch16 224 快照导出视觉编码器时还要安装 PyTorch、Transformers 和 ONNX。导出用过的版本为 2.12.1、5.13.0 和 1.20.1。已有编码器时可跳过第一条命令。先在单独目录训练，确认结果后再把同名 ONNX 和 JSON 依次放到媒体目录的 `crawl/` 下。

```sh
python -m scripts.export_naiwa_encoder ../snapshot ../encoder.onnx
python -m scripts.train_naiwa_vision --manifest ../samples.json --encoder ../encoder.onnx --output ../local-model/naiwa-vision.json --report ../local-model/report.json --cache ../local-model/features --min-recall 0.97
```

标注文件为 JSON 数组，每条包含相对于标注文件的图片路径 `path`、`label`（奶蛙 `naiwa`、普通奶龙 `nailong`、存疑 `exclude`）和同模板组名 `group`。可附原件 `sha256`。每类都需要多组图片。请看图标注，不能把待审状态当成正类。文件摘要相同的样本只计一次，同模板和特征余弦相似度至少 0.96 的样本归在一起。

默认按组分五折，一折测试、一折验证，其余训练。可将额外来源标为 `"external": true`，与内部重合的外部组不计分。复现实验时也可对全部样本指定 `split`，取值为 `train`、`validation`、`test`、`external`、`blind`、专项留出的 `challenge` 或不计分的 `overlap`。不要混用两种划分方式。同组跨集合时固定划分会报错。

训练时冻结编码器。默认只用训练集内的分组交叉预测找容易错放的普通奶龙，再用验证集选择加权系数、正则化强度和阈值。在满足最低验证召回率的参数中优先选择普通奶龙拦截率高的组合。

如果白底小手奶龙、动画近景经常混入候选，可在清单中给核实过的样本加 `"detail": true`，在训练命令末尾加 `--details`。先按模板分组，再仅对训练集里标记的原图裁取偏上的局部，宽图取左、中、右三处。每张图保留全图，额外裁图的样本权重合计为 1。此模式固定 `C=3`、阈值 0.5，验证集未达到 `--min-recall` 时停止导出。报告中的 `training_views` 只统计额外裁图。爬虫仍只对整图推理一次。

报告按集合列出准确率、奶蛙精确率和召回率、普通奶龙拦截率及误判数量。评估高清图时按原图短边至少 1024 像素筛选，单独查看未参与调优的站点和模板。验证目标不保证新站点也能达到。报告含本地文件路径，请妥善保管。

### 新增网站和定期抓取

在 `backend/` 使用项目 Python 环境运行。命令行和后台共用当前图库的 `crawl/crawl.sqlite3`，其中包含链接、原图、来源、尺寸、指纹和失败记录。不要把缓存对外提供下载。使用临时图库时同时指定对应的 `--storage` 和 `--inbox`。

```sh
python -m scripts.crawl_web --limit 30
python -m scripts.crawl_web --source bilibili --source gengtu --source directory --new-sites --pages 5
python -m scripts.crawl_web --source github --source pixiv --pages 3 --limit 0
python -m scripts.crawl_web --seed https://milkyfrog.com/design --follow-sites --pages 8 --limit 20
python -m scripts.crawl_web --resume --limit 60
python -m scripts.crawl_web --report
python -m scripts.crawl_web --interval 60 --limit 30
```

- `--source` 和 `--seed` 可重复。指定来源、入口或搜索词时，默认图源不再自动加入。入口只读取公开 HTTPS 页面，识别带奶蛙关键词的图片、原图链接、结构化数据和分页。`--follow-sites` 额外跟随入口中明确提到奶蛙的其他网站链接。每轮重读入口，子页面优先处理未访问的，24 小时后可重查。每个相册默认最多读 2 页，可用 `--pages` 调整。
- 可选的 `--query "奶蛙 高清壁纸"` 使用 [Brave 图片搜索](https://api-dashboard.search.brave.com/app/documentation/image-search/get-started)，需在进程环境中设置 `BRAVE_SEARCH_API_KEY`，可能产生费用。后台不调用此服务。密钥只发给搜索接口。
- 每个来源每轮默认最多新增 3000 条链接，`--discover` 可调整。原图队列跨轮、跨来源共享，来源参数只限定发现范围。`--limit 0` 只发现链接，`--resume` 只处理队列。`--interval` 按分钟指定两轮之间的等待时间，至少 15 分钟。命令保持前台运行，按 Ctrl+C 结束，不会自动加入待审或发布。
- 旧版可能把更清晰的原件标为“重复”。缓存里仍有原件的会自动重新比对。只有链接、缺少原件摘要的旧记录可在 `backend/` 执行 `python -m scripts.crawl_web --retry-duplicates --limit 30` 分批复查。此命令会重新下载，每轮最多检查 30 张，仍遵守短边和识别条件。
- 默认保留短边至少 1024 像素的静态 JPEG、PNG 和 WebP，不放大。按来源地址、文件摘要和画面比对待审、已退回、图库原图、历史原图和缓存。视觉比对包含水平镜像，可能漏掉大幅裁切、加字或换背景的版本，也可能误判相似作品。无法解码或超过 2500 万像素的旧图仅按摘要比对，可在报告中查看数量。所有图源确认入队时再次核对。首次生成指纹需要读取原图，耗时较长。
- 单个原件最多 25 MiB、2500 万像素。原件缓存默认 2048 MiB，预留一个原件的空间，达到上限会停止，可调高 `--cache-mb`。图片下载失败后至少等一小时再试。降低 `--min-edge` 可重查之前尺寸不足的图片。`--report` 查看累计统计、近期图源错误和页面错误。
- 采集器检查 robots.txt，限制同站请求频率。图片或页面返回 401、403、429 时，该域名暂停至少一小时，服务器要求更长等待时间时按其要求执行。依赖登录、脚本渲染或缺少文字线索的页面可能漏抓。采集数量和尺寸不能保证图片内容相关、清晰或覆盖全部网站。

## 在 VS Code 里使用

需要保存动图、读取本地 HTML 或指定下载目录时，用命令行下载器。它可以独立运行，无需启动数据库或后台。

1. 在项目根目录按 `⇧⌘P`（Windows 用 `Ctrl+Shift+P`），选择 **Tasks: Run Task → Naiwa: Download Images**。
2. 在终端粘贴奶蛙 Hub 的分类、搜索结果或详情页网址，也可以直接输入下表中的筛选词。
3. 回车使用默认格式。批量下载默认选静态 JPG 和 PNG，单张详情页默认保留原格式。希望批量下载时包含 GIF、WebP 和动画 PNG 可输入 `y`。
4. 核对候选数量、编号和预计大小，输入 `y` 确认，直接回车即可取消。完成后在后台的 **审核** 页按 **选文件夹**，选择 `storage/inbox/images/`。单独选择这个目录不会读取上一级的 `sources.jsonl`。要自动带入来源标题，请用后台的 **爬虫**。

| 输入示例 | 选择范围 |
| --- | --- |
| `https://naiwahub.com/zh/topics/belly-laugh` | 「捧腹大笑」分类网页已加载的条目 |
| `https://naiwahub.com/zh/memes?q=捧腹大笑` | 站内搜索结果网页已加载的条目 |
| `https://naiwahub.com/zh/memes/dot-naiwa-0325` | 这张 GIF 原件，保存在 extras |
| `捧腹大笑` | 在整份公开索引中查找关键词，可用空格分隔多个必须同时出现的词 |
| `系列=奶蛙`、`心情=开心`、`标签=经典表情` | 在整份公开索引中按一个分类精确筛选 |

### 如何获取更多结果

奶蛙 Hub 的列表通常只在首屏 HTML 中提供前 100 项。程序会提示已加载数和可识别的总数。要保留站内搜索或主题的精确范围，可以在 Chrome 中展开所需的「再看」结果，按 `⌘S` 或 `Ctrl+S`，选「网页，全部」保存。把保存的 `.html` 文件完整路径贴到工具中，核对读取到的条目数。工具只解析其中的图库编号，不执行网页脚本。若浏览器没有保留动态加载的条目，请改用关键词、角色、心情或标签筛选公开索引。

工具从公开网页读取条目编号，按编号匹配[奶蛙 Hub 的公开仓库](https://github.com/fisher-byte/NaiwaHub)，只下载 `originals/` 下的图片，逐份核对字节数与 SHA-256。它不请求该站 [robots.txt](https://naiwahub.com/robots.txt) 限制的下载接口。公开仓库与实时网站的更新、标签及检索方式可能不同。未匹配的条目会跳过，最多列出 10 个编号。隐藏条目、转换预览、修复副本和视频不在下载范围。

## 命令行下载的文件与重跑

- `storage/inbox/images/` 存放校验通过的静态 JPEG、PNG 原始字节。原件以内容的 SHA-256 命名，同一内容只存一份。
- `storage/inbox/extras/` 单独存放 GIF、WebP、动画 PNG。当前正式图库不接收这些格式。
- `storage/inbox/sources.jsonl` 每行一条来源记录。奶蛙 Hub 条目包含详情页、原文件网址、编号、文件名、标签和索引提供的权利信息。目录默认不进 Git，分享前请检查网址是否包含私人参数。
- 请求按顺序执行，间隔至少一秒。单个文件最大 25 MiB。按 `Ctrl+C` 可中断，重新运行会校验并跳过已完成文件。删除的原件会重新下载。同名文件损坏时先移出目录再重跑。遇到 401、403 或 429 会停止。
- 已有文件会保留在相同目录中。希望不同批次分开时请使用下方的 `--output`。数据不自动传入正式图库。

按[网站使用条款](https://naiwahub.com/zh/terms)和[公开仓库的权利说明](https://github.com/fisher-byte/NaiwaHub/blob/main/RIGHTS.md)，下载不代表取得在其他网站公开分发的许可。公开前请逐项核实来源、作者和许可。系列和标题由来源站提供，可能混有仅含奶龙等不符合收录范围的图片。

## 命令行

从项目根目录执行。Windows 可将 `../.venv/bin/python` 替换为 `..\.venv\Scripts\python.exe`。默认只预览，添加 `--download` 才保存文件。

```sh
cd backend
../.venv/bin/python -m scripts.download_images 'https://naiwahub.com/zh/topics/belly-laugh'
../.venv/bin/python -m scripts.download_images --query 大笑 --series 奶蛙 --limit 10 --download
../.venv/bin/python -m scripts.download_images --tag 经典表情 --formats jpg png gif webp --output ../storage/classic --download
../.venv/bin/python -m scripts.download_images --help
```

`--limit` 按筛选后的候选顺序计数，包含已下载项。第二次运行时提高或去掉上限即可继续。`--formats png` 显式选择 PNG 时也包括动画 PNG。

### 其他公开网站

通用模式只解析静态 HTML。请确认网站允许自动下载，并遵守频率和使用范围限制。把示例网址替换为目标网址。

```sh
../.venv/bin/python -m scripts.download_images --gallery 'https://example.org/gallery' --pages 2
```

默认识别带 download 属性的链接及 JPG、JPEG、PNG 直链，只保存实际可解码的静态 JPEG 和 PNG。`--pages` 沿 rel=next 翻页。`--inline` 改为读取网页 img 标签，可能包含图标和缩略图。默认仅访问输入域名的标准 HTTP 或 HTTPS 端口，需使用独立图片域名时加 `--allow-host cdn.example.org`。通用模式不执行 JavaScript，不自动登录，无自动识别原件或授权状态的保证。
