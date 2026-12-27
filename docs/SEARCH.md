# 搜索模型

访客会写“不想上班”“累成狗”或“tired”，这些字不在标签里。搜索模型读得懂它们，只找出图里真的看得出这个意思的图片。

模型在 [naiwa-yolo-model](https://github.com/JunWeiLi233/naiwa-yolo-model) 里。可以在本机按需运行，也可以连接已经运行的 HTTP 服务。两种方式都无需在 API 的 Python 环境中安装 PyTorch。

输入时只查联想词和普通文字。按回车、点选联想词、点击“搜索相关图片”或打开带搜索词的链接后，才会查询相关图片。纯编号始终走普通搜索。

## 本机按需运行

将可信的本地模型仓库放在项目根目录的 `.naiwa-search/` 下（已验证版本 `0400141`）。这个目录不提交到 Git。若模型在其他目录，建索引时加上 `--models 模型仓库目录`，并将 `NAIWA_SEARCH_MODELS` 设为同一目录的绝对路径。

需要模型仓库的 `scripts/search.py`、`scripts/suggest.py`、`model/search.pt`、`model/suggest.pt`、`data/search_pinyin.json` 和 `data/search_typed.json`。构建用的 Python 需要 PyTorch、Transformers、NumPy 和与后端相同的 Pillow，也用于启动模型。可通过环境变量 `NAIWA_SEARCH_PYTHON` 指定解释器的完整路径。

```powershell
python -X utf8 backend/scripts/search_index.py --compile
bun run dev:demo
```

示例图库按图片名称、系列、标签和 `frontend/demo/search.json` 里的补充描述生成索引。首次构建后，`bun run dev:demo` 会检查模型目录中已有的示例索引，图片、描述或模型更新时再生成。后台临时添加的图片仍然可以用名字或标签查找。联想词更新后请刷新页面。

- 输入 `ys`、`shengqi`、`haol` 分别提示“艺术”“生气”“好累”。联想词由模型预先筛选、排序和关联图片，输入时由拼音规则匹配。每个词最多预存 30 张图片。
- 提交“我要累死了”可测试实时搜索。第一次提交词表外的查询时才启动本地 CPU 进程，最多等待 12 秒。空闲 3 分钟后退出。最近 256 次不同查询的结果只缓存在 API 进程内。模型无响应时保留普通搜索，30 秒后允许重试。
- `--compile` 会额外生成约 237 MB 的 CPU 模型，缩短冷启动时间。请勿从不可信来源加载脚本或编译文件。模型项目更新后重新构建。

**正式图库要单独建索引。** 在模型仓库按下节的第一条命令生成带原图摘要的 `review/search_index.pt`。回到本项目执行 `python backend/scripts/search_index.py --models 模型仓库目录 --export --compile`，将 `NAIWA_SEARCH_MODELS` 设为该目录的绝对路径并重启 API。正式图库只读取 `search_index`，示例图库只读取 `demo`。新增或更换原图后重新生成并导出。Mock 保持原有行为。

## 使用 HTTP 服务

设置 `NAIWA_SEARCH_URL` 后优先使用该服务。搜索等 1.5 秒，联想等 0.5 秒。没有服务或本地索引时，只查编号、名称、标签和系列。

1. 在 naiwa-yolo-model 里建索引。图片目录里要有导入图库时用的原文件。

   ```sh
   python scripts/search.py index data/search_paragraphs.json data/search_shows.json --pictures 图片目录
   python scripts/search.py serve --port 8770
   ```

2. 在这个项目根目录的 `.env` 里写上地址，再重新启动 API。

   ```sh
   NAIWA_SEARCH_URL=http://127.0.0.1:8770
   ```

3. 打开 <http://127.0.0.1:8000/api/v1/memes?ask=不想上班>，检查结果。再打开 <http://127.0.0.1:8000/api/v1/suggestions?q=haol>，里面应该有“好累”。

## 要知道的

- **图片用 SHA-256 对应。** 压缩或修改过的图片和原文件不同，模型找得到，网站却对不上，所以不会显示。
- **新图片要先写一段描述，再列出图里真正看得到的东西。** 写法见 naiwa-yolo-model 的 `docs/search.md`。写好以后，重新建索引，再重启模型。没有描述的图片仍然可以用编号、名称、标签和系列找到。
- **提示的词一定找得到图片。** 图片移进回收站以后，只有它才有的词也不再提示。
- **提示不看访客以前搜过什么。** 哪个词排在前面，是模型估计的，不是真的搜索次数。
- **回收站里的图片不会出现。** 模型还记得它们，但是 API 会去掉。
- **查询隐私。** 按需运行时只查询本机模型。HTTP 模式会把查询发给配置的服务。文字在网址里，uvicorn 的访问日志里也看得到。
- **最多 100 张。** 模型觉得都不合适时，一张也不给。
- **现在只能在同一台电脑上用。** 模型只监听 127.0.0.1。上线以前，要另外决定它在哪里运行。
