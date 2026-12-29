# 搜索模型

新版列表搜索的参数、排序与示例见 [Search Core](#search-core)。现有 Frontend 保持原来的调用方式。

访客会写“累成狗”或“tired”。即使原标签没有这些字，模型也能根据图片描述、合集和常用说法查找相关图片。结果的准确度取决于描述质量。

模型在 [naiwa-yolo-model](https://github.com/JunWeiLi233/naiwa-yolo-model) 里。可以在本机按需运行，也可以连接已经运行的 HTTP 服务。两种方式都无需在 API 的 Python 环境中安装 PyTorch。

输入时只查联想词和普通文字。按回车、点选联想词、点击“搜索相关图片”或打开带搜索词的链接后，才会查询相关图片。纯编号始终走普通搜索。

## 轻量搜索

按[轻量模型](ADMIN.md#轻量模型)安装并设置 `NAIWA_LIGHT_MODELS`。已配置的 `NAIWA_SEARCH_URL` 仍然优先。使用本地搜索时，轻量模型目录优先于 `NAIWA_SEARCH_MODELS`。

`bun run dev:demo` 和 `bun run dev` 分别检查模型目录下的 `review/student_demo.npz` 和 `review/student_search_index.npz`。每份索引都有同名的 `.json` 联想词表。首次启动时自动构建，后续按需更新。轻量版忽略 `--compile`，保留完整版的索引与编译文件。

手动重建示例索引时，在项目根目录运行 `.naiwa-light/.venv/Scripts/python.exe -X utf8 backend/scripts/search_index.py --light --models .naiwa-light`。真实图库使用下文的 `--real` 命令，保留 `NAIWA_LIGHT_MODELS`，无需指定完整版的 Python。补充描述从轻量模型目录下的 `review/search_pictures.json` 读取。

## 本机按需运行

使用可信的本地模型仓库（已验证版本 `0400141`）。默认目录 `.naiwa-search/` 不提交到 Git。需要模型仓库的 `scripts/search.py`、`scripts/suggest.py`、`model/search.pt`、`model/suggest.pt`、`data/search_pinyin.json` 和 `data/search_typed.json`。构建和运行模型的 Python 需要 PyTorch、Transformers、NumPy，示例图库还需要与后端相同的 Pillow。可通过环境变量 `NAIWA_SEARCH_PYTHON` 指定解释器的完整路径。

### 真实图库

在项目根目录执行以下命令。后端 Python 只读连接 PostgreSQL，按当前上架图片的名称、标签、系列和补充描述整理输入，再交给模型 Python 构建。生成前会逐张核对当前原图和数据库的 SHA-256。全程不修改数据库、原图或待审目录。

```powershell
$env:NAIWA_SEARCH_PYTHON = (Get-Command python.exe).Source
Set-Location backend
../.venv/Scripts/python.exe -X utf8 -m scripts.search_index --real --compile
Set-Location ..
bun run dev
```

没有名称、标签或系列时，可在模型目录下的 `review/search_pictures.json` 提供补充描述。用**当前原图的完整 SHA-256 小写值**作键，避免把同一编号的旧描述用在新图片上。以下是单条记录的格式，按需填写字段。

```json
{
  "原图的 64 位摘要": {
    "tag": ["场景"],
    "series": "雨夜都市",
    "zh": "奶蛙靠着车窗看雨。",
    "shows": ["车窗", "下雨"],
    "also": ["等雨停"]
  }
}
```

图库已有的标签、系列优先于对应的补充字段。也可用 `en` 添加英文描述。模型自动标注可能出错，尤其是仅有合集、没有逐图描述时。索引脚本不会自动改写补充文件或将模型预测写回图库。没有任何描述的图片按编号查找。

真实图库使用 `review/search_index.pt`、`search_index.json` 和可选的 `search_index.cpu`。可将 `NAIWA_SEARCH_MODELS` 指向另一份可信模型目录。首次构建后，`bun run dev` 会用 `--if-changed` 检查索引，图片、有效描述或模型变化时再生成。更新失败时保留原有文件，仍可按普通文字搜索。下架和替换即时按原图摘要过滤，新增描述或手工重建后需重启 API。若沿用模型仓库手工生成的 `review/search_index.pt`，请使用 `python backend/scripts/search_index.py --models 模型仓库目录 --export --compile` 更新联想词，自动检查会保留这类手工索引。Mock 不加载本机索引。

### 示例图库

在项目根目录用模型 Python 构建，示例索引单独保存在 `review/demo.*`。

```powershell
python -X utf8 backend/scripts/search_index.py --compile
bun run dev:demo
```

示例图库按图片名称、系列、标签和 `frontend/demo/search.json` 里的补充描述生成索引。首次构建后，`bun run dev:demo` 会检查默认目录中已有的索引，图片、描述或模型更新时再生成。后台临时添加的图片仍然可以用名字或标签查找。联想词更新后请刷新页面。

- 输入 `ys`、`shengqi`、`haol` 分别提示“艺术”“生气”“好累”。联想词由模型预先筛选、排序和关联图片，输入时由拼音规则匹配。每个词最多预存 30 张图片。
- 提交“我要累死了”可测试实时搜索。第一次提交词表外的查询时才启动本地 CPU 进程，最多等待 12 秒。空闲 3 分钟后退出。最近 256 次不同查询的结果只缓存在 API 进程内。模型无响应时保留普通搜索，30 秒后允许重试。
- `--compile` 会额外生成约 237 MB 的 CPU 模型，缩短冷启动时间。请勿从不可信来源加载脚本或编译文件。模型项目更新后重新构建。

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

## Search Core

Phase 3.3.2 E1–E6 扩展 `GET /api/v1/memes`，沿用原有的 `data`、`liked_ids`、`total` 和 `next_cursor`。本阶段无需迁移数据库或安装依赖。公开页面仍发送原参数，[TypeScript 客户端](../frontend/naiwa.ts) 的 `Search` 类型已支持新参数。所有字段与取值见 [API 契约](API.md#3-列表搜索筛选与排行)。

### 模式选择

| 场景 | 推荐请求 | 行为 |
| --- | --- | --- |
| 旧 Client | 不传 mode 和新参数 | 现有 q、ask、排序和 Cursor 行为不变 |
| 浏览图库 | `mode=text&tag=经典` | 没有搜索词时按最新收录排序 |
| 输入预览 | `mode=text&q=经典%20大笑&sort=relevance` | 仅查文字，即便传了 ask 也不调用模型 |
| 提交搜索 | `mode=hybrid&q=经典%20大笑&sort=relevance` | 文字与模型取并集，按 ID 去重，再应用所有明确筛选 |
| 选择排序 | `mode=hybrid&q=大笑&tag=经典&sort=likes` | 模型命中也必须有经典标签，整个结果集按赞数降序 |

- 新模式以 q 搜索文字，缺少 q 时使用 ask。hybrid 使用 ask 作为模型输入，缺省时使用 q。编号查询完全跳过模型。没有配置模型、服务超时或模型没有结果时，普通文字搜索仍然可用。
- 新模式有搜索词时省略 sort 默认按 relevance。无搜索词时默认 newest。Swagger UI 和由 OpenAPI 生成的 Client 可能主动传入默认值 newest，需要相关性时请显式选择 relevance。
- 对未指定 mode 的请求，单独传 sort=relevance 也会启用新文字匹配。此时只有显式传入 ask 才会调用模型。仅添加非默认扩展筛选时，旧版 ask 仍然优先，但结果必须满足所有筛选。
- 建议切换到新模式后每次只发一个列表请求，直接传递原始输入。输入联想仍用 `GET /api/v1/suggestions`。无匹配时返回空 Page，页面可提示减少关键词或清空筛选，不自动将 AND 改为 OR。

### 匹配与排序

1. 查询词和图库字段都做 Unicode NFKC 标准化，再由数据库统一转换大小写。支持纯数字、全角数字、前导零、`NW-000012`、`nw12`、`#12`、`第 12 号`、`奶蛙 12！`、`编号 12，站立`。URL 里的井号需编码为 `%23`。已合并编号定位主图，撤销合并后重新定位原图。
2. 空白、逗号、顿号、句号、分号、冒号、问号、感叹号可分词。每个词都要匹配名称、任一 Tag 或 Series，允许跨字段。多个匹配字段只取最佳分。`经典 12` 同时要求编号与文字。先解析编号，再对文字做下方的 Compact Matching。
3. 仅在当前筛选内未找到文字结果时，尝试去除「奶蛙」「图片」「梗图」「表情包」。不把只含通用词的搜索放宽到全部图片。不会将奶龙与奶蛙互换。查询不涉及同义词、拼音词典或隐藏关键词。
4. 在相同匹配层级内，每个词精确匹配名称、标签、系列分别得 100、95、90 分。名称前缀 85 分。名称、标签、系列子串分别为 80、75、70 分。取平均分，按 1、5、25、100、1000 赞五个门槛最多加 5 分。纯模型命中得 60 分，保留模型顺序。文字和点赞合计同分时，模型命中的图片按模型顺序排在前面，其余按 ID 降序。
5. 重复 tag 用 `tag_mode=all` 取交集或 `any` 取并集。重复 exclude_tag 命中任意一项即排除。series 为精确匹配。点赞范围含上下限，包括零。收录时间用北京时间 UTC+8 的自然日，含起止日。非法区间返回 `422 INVALID_ARGUMENT`。
6. 每页沿用同一组参数。更换模式、关键词、筛选、排序，或模型返回的在架 ID 顺序变化会导致旧 Cursor 失效。遇到 `422 INVALID_CURSOR` 时清空 Cursor 从第一页重取。沿用 v1 实时分页，点赞、下架等并发修改可能改变次序。

### E4 · Compact Matching

仅对新版列表查询生效。客户端发送原始输入，保留空格和标点，模型仍收到原文。名称、每个标签、合集分别匹配，数据库原值和显示文字不变。

- NFKC 后忽略空白、常用中英文标点、引号、括号、连接符和下划线。保留百分号、加号、乘除号和 Emoji 等有意义的字符。单独查询 `_` 或 `%` 仍作字面匹配。只输入被忽略的标点返回空页，纯空白沿用参数校验返回 422。
- `sort=relevance` 依次优先匹配原文标题（忽略大小写与全半角）、去掉空格标点后相等的标题、单字段连续命中、分散的多词 AND 命中。同层使用上方评分。显式 `likes`、`oldest`、`newest` 仍按所选方式排序。
- 保留分词信息使 `经典 大笑` 仍能跨字段匹配。只输入 `经典大笑` 时先查单字段连续匹配，未命中才尝试下方 E6 的拆词。精确 `tag`、`series`、`exclude_tag` 筛选不做紧凑匹配。

### E5 · Suggestions

`GET /api/v1/suggestions?q=...` 沿用 `{"data": ["候选原文"]}`。有模型时合并模型候选和在架图片的名称、标签、合集。没有模型时三种图库来源仍可联想。编号、纯标点和已完整输入的候选不补全。

前缀优先于中间子串，同层先保留模型候选顺序，再按本地候选对应的不同在架图片数、最高点赞数降序及原文顺序排列。相同文字出现在同一张图片的多个字段时只计一次。忽略空格、常用标点、全半角和大小写去重，最多返回 8 条。模型候选须关联仍可见的文件。下架、合并来源和待审图片不提供候选。

| 已收录名称 | 试用输入 | 预期 |
| --- | --- | --- |
| 不发奶龙，从我做起 | `mode=text&q=不发奶龙从我做起` | 命中原始名称 |
| 你好，世界 | `/suggestions?q=你好，` | 可补全「你好，世界」 |
| intheaeroplane | `/suggestions?q=in%20the` | 可补全「intheaeroplane」 |

这些示例依赖图库内容。可用 `tests/test_search_core.py` 中的隔离数据复测。前端高亮时需要从紧凑匹配位置映射回候选原文，不能直接使用输入长度截断。翻页继续传同一份原始查询。

### E6 · 连续中文、词序与间距

如果图片名称是「大笑」且标签有「经典」，输入 `经典 大笑` 可以直接跨字段命中。输入 `经典大笑` 时，后端按以下顺序尝试，选中第一个在当前 Filter 内有文字结果的策略。

1. `direct` 优先完整查询。如果另有一张在架图叫「经典大笑」，只保留连续匹配的文字结果。
2. `generic` 沿用原有通用词处理。比如「大笑表情包」找不到时再查「大笑」。
3. `vocabulary` 用全部在架图片的 Tag 和 Series 尝试完整拆词。示例需要「经典」「大笑」都出现在这个词表里。拆成两词后，允许分别命中同一张图的名称、标签或合集。
4. `generic_vocabulary` 先去掉通用词，再尝试拆分，例如「经典大笑奶蛙」。

只有包含汉字的连续片段才启用拆词，每段至少两个字符，不能丢掉未知前后缀。优先选择词数最少的完整拆法，同词数优先左侧较长的词。不会把「经典未知词」简化成「经典」，也不会把「大笑大笑」自动缩成「大笑」。同名 Tag 或 Series 在所有关联图片下架后即退出词表。仅名称命中不产生新词。

`relevance` 保留 E4 的四档优先级。分散匹配中，先看同一字段中各词首次出现的位置是否按输入顺序且互不重叠，再比较这些词之间的总间隔，越短越靠前。例如「愤怒 模式」优先返回「愤怒模式」，接着是「愤怒的模式」「愤怒的其他模式」，最后才是「模式很愤怒」。其余按上面的分值、模型顺序和 ID 排序。模型候选在选定文字策略后合并，同样受明确 Filter 约束。拆词策略或拆词结果改变时，从第一页重新获取 Cursor。

### Local Admin 搜索诊断

从 VS Code Terminal 的项目根目录运行，只需 PostgreSQL 在线。默认 `text`，不写入图库，输出 JSON。若传 `--hybrid`，会使用与公开 API 相同的模型配置，HTTP 模式会把查询发给已配置的服务。

```sh
bun run search:debug "经典大笑" --limit 5
bun run search:debug "经典 大笑" --tag 经典 --sort likes
bun run search:debug "经典大笑" --hybrid
```

- 先看 `normalized`（去分隔符的对照文本）、`number`、`tokens`、`strategy`，再看分页前的 `total` 和本页 `data`。编号和纯标点分别显示 `id`、`empty`。没有文字结果时显示最后尝试的策略。翻页保留原参数，加 `--cursor` 和返回的 `next_cursor`。
- `model.source` 为 skipped、disabled、local 或 http，分别表示跳过、未配置、使用本地词表或模型、调用 HTTP 服务。`candidates` 和 `visible` 分别是返回数量与在架数量，均在显式筛选前统计。返回零条也可能是服务不可用。`elapsed_ms` 包括诊断额外查询，不能当作公开 API 延迟。
- 每张图的 `matches` 列出命中字段和分值，只有各词最高分参与文字平均分。`text_match=false` 表示未满足全部文字条件，模型单独命中只计 60 分。`tier` 从 3 到 0 代表原文标题、紧凑标题、连续匹配、分散匹配。`gap` 为首次出现的总间隔，无同字段顺序匹配时为 null。`score` 已含 `likes_bonus`，不含档位、间隔和 `model_rank`。纯编号定位没有文字分。
- 启动独立 Local Admin 后也可以向 `http://127.0.0.1:8765/checks/search` 发送 POST，Header 需包含 `X-Naiwa-Admin: 1`，JSON Body 例如 `{"q":"经典大笑","mode":"text","limit":5}`。支持列表 API 的 Filter 和 Cursor，数组参数使用 JSON 数组，只接受 text 或 hybrid，必须传 q 或 ask。公开 API 和 Demo 不挂载此接口。

### 用 Mock API 复测

使用 24 张样图的初始状态。在 Swagger UI 的 GET /api/v1/memes 中填写以下参数，列表参数逐项添加。不要把 Mock 的预期编号用于真实图库。

| Query string | 预期 ID 顺序 |
| --- | --- |
| `mode=text&q=第%2012%20号` | 12 |
| `mode=text&q=经典%20大笑&sort=relevance` | 3、1、17、9 |
| `mode=text&q=经典%20黑板&sort=relevance` | 1、22、17 |
| `mode=text&tag=经典&tag=艺术&tag_mode=any&exclude_tag=大笑&min_likes=50&sort=likes` | 4、22、2、13 |
| `mode=text&added_after=2026-01-01&added_before=2026-01-01&max_likes=0` | 24、23 |
| `mode=hybrid&q=大笑&tag=艺术&sort=relevance`（无模型） | 21、9 |

在 VS Code Terminal 从仓库根目录运行 Backend 回归测试，无需停止真实服务。

```sh
cd backend
NAIWA_TEST_POSTGRES=0 ../.venv/bin/python -m pytest -q tests/test_search_core.py tests/test_contract.py tests/test_finder.py tests/test_merges.py
```
