# 前端（React + TypeScript + Vite）

奶蛙档案馆的前端应用，共 8 个页面，同时适配桌面和手机（宽度小于 768px 时是手机布局）。图片、搜索、分类、排行、点赞和账号都来自后端的 `/api/v1`。

管理图库的后台也在这里，它的代码在 `src/admin/`，见下面的 [后台](#后台)。

## 启动与构建

在项目根目录运行下面的一条命令，页面和一个测试用的后端会一起启动。然后打开 <http://127.0.0.1:5173/>。

```sh
bun run dev       # 示例图库，等同于 bun run dev:demo
bun run dev:mock  # 固定的 24 张测试图片
bun run dev:real  # 真实图库，先按根目录 README 配置 PostgreSQL
bun run dev:all   # 真实图库和本机管理后台
```

也可以分开启动。先启动一个后端，三个里选一个，它们都用 8000 端口：

| 后端 | 里面有什么 | 怎么启动 |
| --- | --- | --- |
| 示例图库 | 页面自己的 40 张奶蛙、5 个头像和一个示例账号。重启后还原 | 下面的第一条命令 |
| Mock API | 24 张写着编号的测试图片。重启后还原 | VS Code 的任务 `Naiwa: API (Mock)` |
| 真实图库 | PostgreSQL 里的图片。刚建好时是空的 | VS Code 的任务 `Naiwa: API (PostgreSQL)` |

```sh
# 示例图库，在项目根目录运行
uv run --python 3.11 --with-requirements backend/requirements.txt python -m uvicorn library:create_demo_app --factory --app-dir frontend/demo --port 8000
```

再启动页面：

```sh
cd frontend
npm install
npm run dev       # http://127.0.0.1:5173/
npm run typecheck # 检查 TypeScript 类型
npm test          # 改了点赞或账号以后运行，不用启动后端
npm run build     # 检查类型，再打包到 frontend/dist/
npm run build:admin # 打包后台到 backend/admin/dist/
npm run preview   # 看打包好的网站，也在 5173 端口
```

连着示例图库时，要看示例评论，就用 `npm run dev -- --mode demo` 代替 `npm run dev`。

- **示例账号。** ID 是 1。仓库是公开的，所以密码不在代码里。在项目根目录的 `.env` 里写好 `NAIWA_MOCK_USERNAME` 和 `NAIWA_MOCK_PASSWORD`，示例图库和 Mock API 都用它们。没有写的话，示例图库每次启动换一个新密码，写在终端里，Mock API 没有账号。也可以注册一个新账号。
- **后台。** 示例图库启动后，在 <http://127.0.0.1:5173/admin/> 可以管理里面的图片，网站刷新以后就看得到改动。另外两个后端没有它。用法见 [ADMIN.md](../docs/ADMIN.md)。
- **`.env` 只放在项目根目录。** Git 不会上传它。要用真实图库的话，先运行 VS Code 的任务 `Naiwa: Setup PostgreSQL`，它会建好这个文件，再往里面加别的。如果先有一个没有数据库密码的 `.env`，这个任务会停下来。
- **前端没有 `.env`。** 页面请求自己网址下的 `/api/v1`，Vite 把它转给 `127.0.0.1:8000`，见 `vite.config.ts`。写进前端的设置，访客都看得到，所以不要放密码和密钥。
- **一直用 `127.0.0.1`，不要换成 `localhost`。** 它们的 Cookie 不通用，换了就像没有登录。
- **页面换了网址或端口，就不能点赞和登录了。** 后端只接受它认识的网址，用 `NAIWA_ORIGINS` 告诉它新的，见 [ACCOUNTS.md](../docs/ACCOUNTS.md)。

## 页面和用到的接口

| 页面 | 路由 | 组件 | 接口 |
| --- | --- | --- | --- |
| 首页 | `/` | [LandingPage.tsx](./src/pages/LandingPage.tsx) | 没有，图片和视频在 `public/` 里 |
| 探索 | `/explore` | [ExplorePage.tsx](./src/pages/ExplorePage.tsx) | `/memes`，搜索时还有 `/suggestions` 和 `/categories` |
| 分类 | `/categories` | [CategoriesPage.tsx](./src/pages/CategoriesPage.tsx) | `/categories`、`/memes` |
| 排行 | `/ranking` | [RankingPage.tsx](./src/pages/RankingPage.tsx) | `/memes?sort=likes` |
| 个人主页 | `/profile` | [ProfilePage.tsx](./src/pages/ProfilePage.tsx) | `/me/likes`，编辑资料时有 `/me`、`/me/password`、`/me/recovery-code`、`/me/avatar`、`/avatars` 和 `/auth/logout` |
| 登录 | `/login` | [LoginPage.tsx](./src/pages/LoginPage.tsx) | `/auth/login`、`/auth/logout` |
| 找回密码 | `/login?recover` | 同上 | `/auth/reset-password` |
| 注册 | `/signup` | [SignupPage.tsx](./src/pages/SignupPage.tsx) | `/auth/register` |
| 图片详情 | `/picture/NW-000029` | [PicturePage.tsx](./src/pages/PicturePage.tsx) | `/memes/29`、`/memes/29/related`、`/memes/29/like`，系列的张数和封面来自 `/memes`，相似的不够时，补上的图片也来自它 |

打开任何页面时，还会问一次 `/me`，看看现在是谁。

原型阶段的 `.html` 地址也能用，例如 `/explore.html`。首页的分类、导览和合影可以直接打开，网址是 `/#albums`、`/#tour` 和 `/#lineup`。

## 接口决定了什么

- **图片不一定有名字。** 没有名字的图片，页面用编号称呼它，例如 NW-000029。名字也可以重复，所以找一张图片时用编号。
- **日期只有收录的那一天。** 它按访客那里的时区算。
- **图片载入以前，位置就留好了。** 接口给了每张图片的宽和高，所以图片载入时页面不会跳。直接打开一张图片的网址时，要等接口回答才知道，那以前先留一个正方形。
- **收藏就是点赞。** 点过赞的图片在个人主页，换一台设备也看得到。没有另外的收藏。
- **网站上还没有评论，因为接口里没有。** 只有示例图库里，图片详情才有评论、回复、赞、踩和举报。`src/data/samples.ts` 里的 `isDemo` 是唯一的开关。
- **示例图库里的评论不会存下来。** 别人的评论是示例，写在 `demo/comments.json` 里。访客写的只留在内存里，刷新、换账号和退出登录以后就没有了，所以下一个人看不到。没有人会收到“举报”。
- **接口有了评论以后，** 让 `comments.ts` 改用接口，去掉 `PicturePage.tsx` 里的 `isDemo`，再删掉 `samples.ts`、`demo/comments.json` 和 `demo/faces/`。
- **登录用户名和昵称分开。** 昵称可以重复，改昵称不影响登录。旧账号可以继续用用户 ID 登录，在编辑资料里验证密码后设置登录用户名。
- **恢复码只显示一次。** 注册、找回密码和换恢复码以后，页面请访客马上存好。
- **点赞要登录。** 访客点赞时，页面请他登录。登录以后替他点上，再回到原来的地方。
- **趋势和分类合集就是图库里的标签和系列。** 图片多的排在前面。`/categories` 同时返回封面编号。趋势优先选点赞最多且前面没用过的图，合集取点赞最多的三张。
- **搜索看编号、名字、标签和系列。** 访客会写“第 15 号”或“圣诞节快乐”，所以 `src/data/search.ts` 先换成接口找得到的。页面不知道所有图片的名字，所以先找访客写的整句话。一张也没有时再放宽：先去掉“奶蛙”“表情包”这样的词。剩下几个词，就找每个词都符合的。只剩一个词，还找不到时从末尾去掉几个字。原话也一起给接口，后端开着[搜索模型](../docs/SEARCH.md)时，图里看得出这个意思的图片排在最前面。个人主页的搜索只在自己点过赞的图片里找，不用模型。
- **打字时会猜访客想搜什么。** 输入时只查询联想词和文字匹配结果。配置[本地混合搜索](../docs/SEARCH.md)后，示例图库里输入“haol”或“hl”可以选“好累”。按回车、选中提示、点击“搜索相关图片”或打开带搜索词的链接后，先查预先算好的结果，未收录的词再交给模型。未配置索引或模型时，只提示标签和系列。

## GIF 预览与本地验证

探索、分类、排行将格式写入网址，搜索和翻页都带上 `media_type=gif` 或 `media_type=static`，全部格式省略该参数。个人主页沿用已点赞列表的全量搜索。单帧 GIF 也有 GIF 标识，老响应没有格式字段时按静态图浏览。

图墙和相关推荐只取 320 或 640 的封面。探索页的 GIF 不参与相似关系排版，也无需等待静态图索引。详情先显示封面，确认格式后才载入原件。GIF 默认播放，系统开启“减少动态效果”时需手动播放。停止播放回到封面。复制或分享使用封面 PNG，保存原图下载 GIF。

完整版和轻量版读取图片信息时发送 `X-Naiwa-Media-Revision: 1`。显示图片用 `api.image(record, size)`，保存用 `api.image(record, 'original', true)`。封面、原图和下载地址中的 `revision` 来自该条记录的 `media_revision`。分类封面使用同次响应的 `cover_revisions`，返回分类页时按后续列表或详情同步更新版本和 GIF 标识。即使尺寸和动画参数完全相同，换图后也会更新地址。

只传编号或旧服务未提供版本时仍可使用原地址。完整版在发现媒体属性变化后沿用 `v` 参数刷新显示。跨域开发时若旧服务的 CORS 预检拒绝新请求头，可用 `createNaiwa(base, undefined, { mediaRevisions: false })` 关闭该请求头。缺少版本时无法核验读取图片期间的换图。

详情页的版本化图片加载失败时，保留可用封面并复查一次详情，持续失败时可手动重试。静态图换成 GIF 后按当前动态效果偏好决定是否播放。同一编号的列表与详情请求按发出顺序更新缓存，迟到的旧响应不能覆盖新媒体。发现静态图与 GIF 互换时，两种格式的总数和游标同时失效。返回列表先隐藏不符合筛选条件的卡片，再从第一页补取到原来的浏览深度。

后台支持选文件、拖放和文件夹导入。GIF 仅供人工审核，点播放查看动画。待审文件后缀有误时，补交同一内容且后缀正确的文件后，审核页会重读预览并保留手写标注。详见 [GIF 媒体约定](../docs/GIF.md)。

在干净的 checkout 和隔离 Python 环境中，从仓库根目录打开 VS Code 终端运行以下命令。浏览器测试只使用合成媒体，并从构建目录读取 `preload.js`。

- `gif_support.py` 使用合成响应，检查桌面、手机、减少动态效果、延迟列表响应、双向换图和审核预览。
- `gif_roundtrip.py` 在随机回环端口启动本机 Admin 和公开 API，用临时 SQLite 检查文件夹混合上传、审核、下载、下架及原静态图。
- `gif_lite.py` 在 Chromium 模拟 Safari 12 缺少的浏览器能力，检查轻量版筛选、分页、详情、手动播放、失败重试和偏好变化。

```bash
npm --prefix frontend ci
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run build:admin
python -m pip install -r backend/requirements-dev.txt playwright==1.56.0
python -m playwright install chromium
python -m pytest -q frontend/tests/browser/gif_support.py frontend/tests/browser/gif_roundtrip.py frontend/tests/browser/gif_lite.py
```

可将 `GIF_UI_PROOF` 指向临时目录保留截图和请求记录。合成响应测试使用本机 5361 端口提供下载，可通过 `GIF_UI_PORT` 改用其他空闲端口。已安装 Chromium 时可通过 `CHROMIUM` 指定可执行文件，省略浏览器安装步骤。

## 目录结构

```text
frontend/
├── index.html                  # Vite 单页入口
├── package.json                # React 19、React Router 7、Hazeglow、Vite、TypeScript
├── tsconfig.json               # 严格模式 TypeScript 配置
├── vite.config.ts              # 端口，以及把 /api/v1 和后台的请求转给后端
├── vite.admin.config.ts        # 打包后台
├── admin/index.html            # 后台的单页入口
├── naiwa.ts                    # API 客户端
├── smoke.mjs                   # 连着 Mock API 测试 naiwa.ts
├── tests/                      # npm test 运行的测试
│   ├── page.mjs                # 在 Node 里打开一个页面，运行 src/ 里的 hook
│   └── switch-account.test.mjs # 赞还没有回音就换了账号，红心和点赞数对不对
├── design_system.md            # 颜色、字体、间距与组件规范
├── demo/
│   ├── comments.json           # 图片详情里的示例评论，写评论的人的头像在 faces/
│   ├── library.json            # 示例图库的图片、标签、点赞数、头像和账号
│   └── library.py              # 用后端的代码和 library.json 启动示例图库
├── public/
│   ├── images/                 # 首页和示例图库的图片，SVG logo
│   └── video/                  # 首页导览演示视频（桌面 / 手机）
└── src/
    ├── main.tsx                # React 挂载入口，引入全部样式
    ├── App.tsx                 # 路由，打开页面时从哪里看起，返回时焦点在哪里
    ├── doublePress.ts          # 连点两下时，第二下算不算
    ├── data/                   # 页面的内容都从这里来，只有这里请求接口
    │   ├── api.ts              # 唯一的客户端，和出错时给访客看的话
    │   ├── account.ts          # 现在登录的账号，登录、注册、改资料
    │   ├── pictures.ts         # 图片、列表、翻页和点赞
    │   ├── categories.ts       # 标签和系列的名字、张数和封面
    │   ├── comments.ts         # 评论，只在示例图库里有，不会存下来
    │   ├── samples.ts          # 示例评论，和它们的开关 isDemo。不会打包进网站
    │   ├── search.ts           # 搜索的文字怎么变成接口的查询
    │   ├── suggestions.ts      # 打字时猜访客想搜什么
    │   └── store.ts            # 上面几个文件共用：内容变了，页面就跟着变
    ├── components/
    │   ├── AppShell.tsx        # 顶栏与手机底部导航
    │   ├── SearchBox.tsx       # 搜索框，和打字时的提示
    │   ├── PictureWall.tsx     # 图片墙，探索、分类、图片详情和个人主页共用
    │   ├── ListEnd.tsx         # 列表的结尾：接着载入，没有载入时再试一次
    │   ├── LoginPrompt.tsx     # 访客点赞或评论时，请他登录
    │   └── Icon.tsx            # SVG 图标与 <Icon /> 组件
    ├── admin/                  # 后台，见下面
    ├── features/
    │   ├── landing/            # 首页开场、滚轮切合集、3D 圆环（拖拽和键盘）、7 步视频导览、合影
    │   ├── auth/               # 9 只奶蛙，以及表单、输入框、检查和恢复码，“编辑资料”也用它们
    │   ├── categories/         # 分类页的两排话题（趋势）和横着滑的合集
    │   ├── picture/            # 图片详情的各个部分：图片、信息、按钮和评论
    │   ├── ranking/            # 排行榜领奖台 Hazeglow WebGL2 背景
    │   └── profile/            # 登录前和登录后的个人主页，“编辑资料”和它的每个画面
    ├── pages/                  # 8 个页面组件
    └── styles/                 # 每页一个文件，图片详情的评论也有一个。base、layout 和 forms 是共用的
```

## 改页面时要知道的

- **只在 `src/data/` 里请求接口。** 组件用 `usePictures`、`useAccount` 这些函数拿内容，用 `explain(error)` 告诉访客哪里不对。所有写入都经过 `api.ts` 里的同一个客户端，它会排队，换账号时才不会把点赞记到别人那里。
- **首页转场由页面统一处理。** 修改滚轮、触屏或键盘操作时，检查从首屏进入分类、切换分类和反向退出，也要检查开启「减少动态效果」后的表现。
- **长页复用 `AppShell` 的「跳转上方」。** 页面底部已有展开按钮时传入 `hideBackToTop`。图墙的分栏和底行对齐由 `pictureWallLayout.ts` 计算。
- **不要在页面里另外记点赞。** 每张图片只存一份，所以在详情里点赞，卡片、排行和个人主页也一起变。按钮先变，再告诉接口，没有成功就变回来。
- **密码和恢复码不能存下来。** 不写进网址、`localStorage`、`sessionStorage` 和日志，换画面时也要清空。
- **接口变了，先改 `naiwa.ts`。** 它在 `src/` 外面，因为测试也用它。直接引用，不要复制。
- **打开图片用链接。** 写 `<Link to={picture.href}>`，不要用 `navigate`。这样访客也能在新标签页里打开它。返回时，浏览器回到原来滚动到的地方，`App.tsx` 把焦点还给那张图片。
- **选中的东西写在网址里。** 探索页和个人主页的搜索是 `?q=`，话题和标签是 `?tag=`，合集是 `?series=`，完整榜单是 `?all`，找回密码是 `?recover`。刷新、返回和分享以后还是原来的样子。
- **返回和刷新时，不要清空列表。** 点链接来的，从第一页重新取。返回、前进和刷新时先显示原来的图片，浏览器才能回到原来滚动到的地方。
- **连点两下时，第二下可能不算。** 半秒之内连点两下，如果第一下换掉了手指下面的东西，第二下就不算。这条规则在 `doublePress.ts` 里，对所有页面的按钮和链接都有效。分类页的话题和合集还有自己的一条，写在 `CategoriesPage.tsx` 里：连点两下只算一下，不会刚选中又放下。两个按钮轮流出现在同一个地方时，例如编辑资料里的“保存”和“关闭”，要写不同的 `key`。否则 React 会把一个改成另一个，第二下就拦不住了。

写代码时，让人也容易读懂：

- CSS 一行写一条声明。先写宽屏，再写手机（`@media (max-width: 767px)`），最后写减少动态效果（`prefers-reduced-motion`）。先看 `base.css` 里有没有现成的颜色和文字样式。
- 名称说明它是什么，例如 `.search-clear`。注释用中文，只写代码看不出来的原因。
- 按下、选中、展开这些状态，写在 `aria-*`、`data-*` 或 `disabled` 上，CSS 根据它们改变外观，例如 `[aria-pressed="true"]`。
- 行内的 `style` 只放运行时才算得出来的值，例如手指点在图片的哪里。

## 后台

后台的代码在 `src/admin/`，文件夹的分法和网站一样。它从网站只引用 `components/Icon.tsx` 和 `data/store.ts`，网站从来不引用它。

| 页面 | 地址 | 组件 |
| --- | --- | --- |
| 概览 | `#/` | [OverviewPage.tsx](./src/admin/pages/OverviewPage.tsx) |
| 审核 | `#/review` | [ReviewPage.tsx](./src/admin/pages/ReviewPage.tsx)，队列在 `features/review/desk.ts`，模型怎么看在 `features/review/opinion.ts` |
| 图片 | `#/pictures`，打开一张是 `#/pictures/NW-000042` | [PicturesPage.tsx](./src/admin/pages/PicturesPage.tsx)，弹窗在 `features/pictures/` |
| 合集、趋势 | `#/categories`、`#/trends` | [CategoriesPage.tsx](./src/admin/pages/CategoriesPage.tsx)，两个页面共用 |
| 用户、官方头像 | `#/users`、`#/users/avatars` | [UsersPage.tsx](./src/admin/pages/UsersPage.tsx) |
| 点赞动态，在示例图库里叫动态 | `#/activity` | [ActivityPage.tsx](./src/admin/pages/ActivityPage.tsx)，图表在 `features/activity/` |
| 服务器 | `#/server` | [ServerPage.tsx](./src/admin/pages/ServerPage.tsx)，接口、算法和图表在 `features/server/` |
| 跑模型 | `#/models` | [ModelsPage.tsx](./src/admin/pages/ModelsPage.tsx)，共享待审列表、进度和建议，筛选和轮询在 `features/models/` |

- **云端模型只给建议。** 两个上传入口都写入待审队列。审核台从 `GET /inbox` 的 `suggestion` 和 `GET /model-review` 读共享建议，保留手动修改和主动清空的字段。设备密钥只交给本地程序，不能写进前端。见[跑模型指南](../docs/MODEL_REVIEW.md)。

示例图库和页面启动以后（见 [启动与构建](#启动与构建)），在 <http://127.0.0.1:5173/admin/> 马上就看得到改动。8765 端口的后台用的是打包好的页面，所以要先运行 `npm run build:admin`，再刷新浏览器。`npm run typecheck` 也检查后台，`npm run build` 打包的网站里没有后台。

改后台时要知道的：

- **地址不要用 `/` 开头。** 后台有时在 `/` 下面，有时在 `/admin/` 下面。页面的地址写在 `#` 后面，用 `<Link>` 打开。
- **会改图库的按钮用 `<PressButton>`。** 双击和按住回车都只算一下，失败时它会告诉用户原因。
- **做完以后用 `say()` 告诉用户。** 它的第二个参数是按“撤销”时要做的事。后台不先问“确定吗”，所以能撤销的都要给它。
- **只在 `data/` 里请求后台。** 请求都写在 `data/api.ts` 里。
- **后台禁止 `data:` 图片、写在 HTML 里的脚本和 `style` 属性。** 规则在 `backend/admin/server.py`。所以图片都是 `src/admin/images/` 里的文件，不要写进 CSS。React 的 `style` 可以用。
- **图片的名称可以没有，也可以重复。** 显示时用 `format.ts` 的 `nameOf`，没有名称时它给编号。地址、`key` 和要找图片的地方，一直用编号。
- **本机轻量扫描** 从 `GET /inbox/scan` 读取本版本的角色判断，复用 `inbox/.model.light.jsonl`。见[本机轻量审核](../docs/ADMIN.md#light)。
- **没有写完的东西存在浏览器里。** 审核和上传时写的名称、合集和标签，键是 `naiwa:v1:` 加文件的 SHA-256。合集和趋势的封面在 `naiwa-admin-covers`，服务器页最近的测试在 `naiwa-admin-tests`。键变了，以前存的就看不到了。
- **本地模型只提供审核建议。** 手审不依赖扫描、水印或分类结果。后台验证待审状态、重复提示和文件摘要，已编辑的草稿优先。详见[管理端说明](../docs/ADMIN.md)。
- **动态页里只有点赞是真的。** 图库还没有地方存评论、收藏和投稿。示例图库里的来自 `demo/activity.json`，头像在 `demo/faces/`，由 `demo/library.py` 加上。所以这一页在正式图库里叫“点赞动态”，名字在 `data/status.ts` 里。图库以后有了它们，就在 `backend/admin/dashboard.py` 的 `read_activity` 里一起返回，再改这个名字，页面不用改。
- **服务器页有三处要跟着后端改。** API 的列表在 `features/server/calls.ts`，少了一个时后端的测试会失败。算法的规则在 `features/server/algorithms.ts`，改了 `backend/app/services/archive.py` 里的排序或筛选，这里也要改，不然页面会说算法有问题。收录的步骤在 `backend/admin/checks.py` 的 `time_import`，它要和 `ingest` 一样。
- **“图片变多时”的数字在 `features/server/growth.json`。** 改了上面的算法以后，按 [POSTGRES.md](../docs/POSTGRES.md) 准备好数据库，在 `backend/` 里运行 `python -m scripts.measure_growth`，它会重新量，再写这个文件。

## 从设计工具重新导出

设计工具导出的是静态 HTML，桌面和手机各一份。只把改动的地方抄进对应的组件和样式，不要整个替换，否则手机布局和页面之间的链接会丢失。

网站只放奶蛙的图片。导出包里的 `naiwa-02.webp` 和 `naiwa-33.webp` 至 `naiwa-41.webp` 已换成 `naiwa-42.webp` 至 `naiwa-51.webp`，不要再放回来。

`public/images/` 里的图片都压缩过，导出包里的没有。所以只拿新增或改过的图片，不要整个覆盖。

## 接入 API

按 [API 文档](../docs/API.md) 调用 [naiwa.ts](./naiwa.ts)。在 `src/` 里直接引用它，不要复制，因为接口改动时只更新这一份。本地服务地址用 `http://127.0.0.1:8000/api/v1`，同源代理用 `/api/v1`。每个页面共享一个客户端实例，跨页面保持同一个浏览器 Cookie。联调时统一使用 `127.0.0.1` 以确保访客 Cookie 生效。

在 VS Code 的 Tasks: Run Task 选择 `Naiwa: API (PostgreSQL)` 使用真实数据，或 `Naiwa: API (Mock)` 使用 24 张测试图片。二者选一，client 与 API contract 相同。

Phase 3.2 注册、登录、Recovery Code 及头像参见 [User System](../docs/ACCOUNTS.md)。未登录时三个点赞操作均返回 401。

登录用唯一的登录用户名 `login_name` 或用户 ID `id`。登录用户名设置后不能修改。注册时将登录用户名用作初始昵称 `username`。昵称可以重复、可以修改，展示用 `display_name`（如 `小蛙#2`）。注册、改密、重置的新密码为 6 到 128 个字符。登录和验证当前密码时仍接受最长 128 个字符的旧密码。

编辑头像时，从 `GET /avatars` 读取官方头像列表。仅在 `allow_custom_avatar` 为 `true` 时允许上传。开关由后端的 `NAIWA_ALLOW_CUSTOM_AVATAR` 控制，无需重新构建网站。
