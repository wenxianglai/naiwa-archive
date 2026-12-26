# 搜索模型

访客会写“不想上班”“累成狗”或“tired”，这些字不在标签里。搜索模型读得懂它们，只找出图里真的看得出这个意思的图片。

模型在 [naiwa-yolo-model](https://github.com/JunWeiLi233/naiwa-yolo-model) 里，是一个单独的程序。API 用 HTTP 问它，所以这里不用安装 PyTorch。

**它是可选的。** 没有设置地址、没有启动或 1.5 秒没有回答时，搜索和以前一样，只看编号、名称、标签和系列。

## 启动

1. 在 naiwa-yolo-model 里建索引。图片目录里要有导入图库时用的原文件。

   ```sh
   python scripts/search.py index data/search_paragraphs.json data/search_shows.json --pictures 图片目录
   python scripts/search.py serve --port 8770
   ```

2. 在这个项目根目录的 `.env` 里写上地址，再重新启动 API。

   ```sh
   NAIWA_SEARCH_URL=http://127.0.0.1:8770
   ```

3. 打开 <http://127.0.0.1:8000/api/v1/memes?ask=不想上班>，检查结果。

## 要知道的

- **图片用 SHA-256 对应。** 压缩或修改过的图片和原文件不同，模型找得到，网站却对不上，所以不会显示。
- **新图片要先写一段描述，再列出图里真正看得到的东西。** 写法见 naiwa-yolo-model 的 `docs/search.md`。写好以后，重新建索引，再重启模型。没有描述的图片仍然可以用编号、名称、标签和系列找到。
- **回收站里的图片不会出现。** 模型还记得它们，但是 API 会去掉。
- **访客写的字只发给这个地址。** API 不保存它们。但是和 `q` 一样，它们在网址里，所以 uvicorn 的访问日志里看得到。
- **最多 100 张。** 模型觉得都不合适时，一张也不给。
- **现在只能在同一台电脑上用。** 模型只监听 127.0.0.1。上线以前，要另外决定它在哪里运行。
