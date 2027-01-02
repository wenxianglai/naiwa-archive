# 前端（React + TypeScript + Vite）

奶蛙档案馆的前端应用，共 9 个页面，同时适配桌面和手机（宽度小于 768px 时是手机布局）。图片、搜索、分类、排行、点赞和账号都来自后端的 `/api/v1`。

管理图库的后台也在这里，它的代码在 `src/admin/`，见下面的 [后台](#后台)。

## 启动与构建

在项目根目录选择一条命令启动网站和后端，然后打开 <http://127.0.0.1:5173/>。切换图库前先在原终端按 `Ctrl+C`。首次使用见[根目录启动指南](../README.md#选择启动模式)。

```sh
bun run dev       # 默认使用真实图库，先配置并启动 PostgreSQL，修改会永久保存
bun run dev:demo  # 临时示例图库，自带 40 张图片，重启后还原
bun run dev:mock  # 固定的 24 张测试图片
bun run dev:real  # 等同于 bun run dev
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
npm run dev         # http://127.0.0.1:5173/，后台在 /admin/
npm run typecheck   # 检查 TypeScript 类型，包括后台
npm test            # 检查搜索、点赞、账号和首页滚动，不用启动后端
npm run build       # 检查类型，再打包到 frontend/dist/，里面没有后台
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
- **更新代码后，注册和用户名登录都返回 422。** Vite 会自动更新页面，已启动的 Python 后端仍在运行旧代码。先在 [本机接口文档](http://127.0.0.1:8000/docs) 检查 `Register` 和 `Login` 是否都有 `login_name`。如果缺少这个字段，在原终端按 `Ctrl+C`，用原来的命令重新启动。示例图库用 `bun run dev:demo`，重启会清空临时账号和点赞。

## 页面和用到的接口

| 页面 | 路由 | 组件 | 接口 |
| --- | --- | --- | --- |
| 首页 | `/` | [LandingPage.tsx](./src/pages/LandingPage.tsx) | 没有，图片和视频在 `public/` 里 |
| 探索 | `/explore` | [ExplorePage.tsx](./src/pages/ExplorePage.tsx) | `/memes`，搜索时还有 `/suggestions` 和 `/categories` |
| 分类 | `/categories` | [CategoriesPage.tsx](./src/pages/CategoriesPage.tsx) | `/categories`、`/memes` |
| 排行 | `/ranking` | [RankingPage.tsx](./src/pages/RankingPage.tsx) | `/memes?sort=likes` |
| 个人主页 | `/profile` | [ProfilePage.tsx](./src/pages/ProfilePage.tsx) | `/me/likes`，编辑资料时有 `/me`、`/me/password`、`/me/recovery-code`、`/me/avatar`、`/avatars`、`/auth/logout` 和 `/me/logout-all` |
| 我的投稿 | `/profile?tab=submissions` | [Submissions.tsx](./src/features/profile/Submissions.tsx) | `GET /me/submissions`、`POST /me/submissions` |
| 消息通知 | `/profile?tab=notifications` | [Notifications.tsx](./src/features/profile/Notifications.tsx) | `GET /me/notifications?category=all`、`POST /me/notifications/read`。网址保留 `category` 和 `unread_only`，批量已读仅影响当前分类。已收录投稿打开图片，退回投稿跳到 `/profile?tab=submissions&submission=123`，评论和回复用 `?comment=` 定位。退回时在通知和原记录显示原因 |
| 公开主页 | `/user/123` | [UserPage.tsx](./src/pages/UserPage.tsx) | `/users/123` 和 `/users/123/avatar`。示例评论还支持 `/user/yumi` 等示例地址 |
| 登录 | `/login` | [LoginPage.tsx](./src/pages/LoginPage.tsx) | `/auth/login`、`/auth/logout` |
| 找回密码 | `/login?recover` | 同上 | `/auth/reset-password` |
| 注册 | `/signup` | [SignupPage.tsx](./src/pages/SignupPage.tsx) | `/auth/register` |
| 图片详情 | `/picture/NW-000029` | [PicturePage.tsx](./src/pages/PicturePage.tsx) | `/memes/29`、`/memes/29/related`、`/memes/29/like`、`/memes/29/comments`，系列的张数和封面来自 `/memes`，相似的不够时，补上的图片也来自它 |

打开任何页面时，还会问一次 `/me`，看看现在是谁。

原型阶段的 `.html` 地址也能用，例如 `/explore.html`。首页的分类、导览和合影可以直接打开，网址是 `/#albums`、`/#tour` 和 `/#lineup`。

## 接口决定了什么

- **图片不一定有名字。** 没有名字的图片，页面用编号称呼它，例如 NW-000029。名字也可以重复，所以找一张图片时用编号。
- **日期只有收录的那一天。** 它按访客那里的时区算。
- **图片载入以前，位置就留好了。** 接口给了每张图片的宽和高，所以图片载入时页面不会跳。直接打开一张图片的网址时，要等接口回答才知道，那以前先留一个正方形。
- **收藏就是点赞。** 点过赞的图片在个人主页，换一台设备也看得到。没有另外的收藏。
- **真实图库的评论和回复先审后发。** 登录后可发言，待审和退回内容仅本人和管理员可见。通过后展示昵称和头像，点击可查看公开主页。未公开主页时显示提示。管理端在「审核 → 评论审核」处理，详见[评论接口](../docs/API.md#图片评论与回复)。
- **示例图库里的评论不会存下来。** 别人的评论是示例，写在 `demo/comments.json` 里。访客写的只留在内存里，刷新、换账号和退出登录以后就没有了，所以下一个人看不到。没有人会收到“举报”。
- **在示例图库里看他人主页。** 点图片详情中评论或回复的头像、昵称即可查看对方的动态、投稿和喜欢。比如打开 [向日葵奶蛙](http://127.0.0.1:5173/picture/NW-000051)，点「玉米地里」。`?tab=post` 打开投稿，`?tab=like` 打开喜欢。点自己写的评论中的头像或昵称会回到「我的」。
- **真实账号的公开主页。** 在「我的 → 编辑资料 → 公开主页」设置简介和公开范围。保存后点「查看公开主页」即可分享。图片详情用 `/memes/{id}/people` 显示愿意公开的投稿人和最近点赞用户。点赞记录默认不公开。公开页用 `/users/{id}` 按栏目分页，动态带 `include_comments=true`。点击评论或回复进入 `/picture/NW-000029?comment=123`，用 `focus=123` 置顶所在主评论，自动展开并高亮目标。动态按评论编号去重。
- **登录用用户名。** 注册时一次填写用户名和密码，昵称默认与用户名相同。改昵称不影响登录。旧账号仍可输入数字或“小蛙#12”，进入“编辑资料”后可以验证密码并设置一次用户名。登录页会填好这台设备上次用的账号。登录后直接去探索，从点赞或评论来的访客回到原处。
- **恢复码只在生成时提供。** 注册、重置密码和更换恢复码后，访客可以下载或复制含用户名、数字账号和恢复码的备份。备份是明文，请妥善保管。找回密码时，粘贴整份备份就能填入这两项，旧版写着“数字账号”的备份也能用。
- **点赞要登录。** 访客点赞时，页面请他登录。登录以后替他点上，再回到原来的地方。
- **趋势和分类合集就是图库里的标签和系列。** 图片多的排在前面。`/categories` 同时返回封面编号。趋势优先选点赞最多且前面没用过的图，合集取点赞最多的三张。
- **搜索看编号、名字、标签和系列。** 访客会写“第 15 号”或“圣诞节快乐”，所以 `src/data/search.ts` 先换成接口找得到的。页面不知道所有图片的名字，所以先找访客写的整句话。一张也没有时再放宽：先去掉“奶蛙”“表情包”这样的词。剩下几个词，就找每个词都符合的。只剩一个词，还找不到时从末尾去掉几个字。原话也一起给接口，后端开着[搜索模型](../docs/SEARCH.md)时，图里看得出这个意思的图片排在最前面。个人主页的搜索只在自己点过赞的图片里找，不用模型。
- **打字时会猜访客想搜什么。** 输入时只查询联想词和文字匹配结果。配置[本地混合搜索](../docs/SEARCH.md)后，示例图库里输入“haol”或“hl”可以选“好累”。按回车、选中提示、点击“搜索相关图片”或打开带搜索词的链接后，先查预先算好的结果，未收录的词再交给模型。未配置索引或模型时，只提示标签和系列。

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
│   ├── switch-account.test.mjs # 赞还没有回音就换了账号，红心和点赞数对不对
│   └── wheel.test.mjs          # 滚轮和触控板推一下，首页走一节
├── design_system.md            # 颜色、字体、间距与组件规范
├── demo/
│   ├── library.json            # 示例图库的图片、标签、点赞数、头像和账号
│   ├── library.py              # 用后端的代码和 library.json 启动示例图库
│   ├── comments.json           # 图片详情里的示例评论
│   ├── profiles.json           # 示例评论作者的简介、投稿和喜欢
│   ├── activity.json           # 后台的动态页里的示例：谁在什么时候做了什么
│   └── faces/                  # 示例用户的头像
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
    │   ├── comments.ts         # 评论展示数据和示例互动
    │   ├── useDiscussion.ts    # 真实评论分页、发言、投票和删除
    │   ├── notifications.ts    # 登录后在页面可见时每 30 秒核对未读数，换账号清空
    │   ├── samples.ts          # 示例评论、用户资料和开关 isDemo。示例数据不会打包进网站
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
    │   ├── landing/            # 首页的四节：开场、逐项浏览的合集和 3D 圆环（拖拽和键盘）、7 步视频导览、合影
    │   ├── auth/               # 9 只奶蛙，以及表单、输入框、检查和恢复码，“编辑资料”也用它们
    │   ├── categories/         # 分类页的两排话题（趋势）和横着滑的合集
    │   ├── picture/            # 图片详情的各个部分：图片、信息、按钮和评论
    │   ├── ranking/            # 排行榜领奖台 Hazeglow WebGL2 背景
    │   └── profile/            # 登录前和登录后的个人主页，“编辑资料”和它的每个画面
    ├── pages/                  # 网站和示例图库的页面组件
    └── styles/                 # 每页一个文件，图片详情的评论也有一个。base、layout 和 forms 是共用的
```

## 改页面时要知道的

- **只在 `src/data/` 里请求接口。** 组件用 `usePictures`、`useAccount` 这些函数拿内容，用 `explain(error)` 告诉访客哪里不对。所有写入都经过 `api.ts` 里的同一个客户端，它会排队，换账号时才不会把点赞记到别人那里。
- **不要在页面里另外记点赞。** 每张图片只存一份，所以在详情里点赞，卡片、排行和个人主页也一起变。按钮先变，再告诉接口，没有成功就变回来。
- **密码和恢复码不能存下来。** 不写进网址、`localStorage`、`sessionStorage` 和日志，换画面时也要清空。
- **接口变了，先改 `naiwa.ts`。** 它在 `src/` 外面，因为测试也用它。直接引用，不要复制。
- **打开图片用链接。** 写 `<Link to={picture.href}>`，不要用 `navigate`。这样访客也能在新标签页里打开它。返回时，浏览器回到原来滚动到的地方，`App.tsx` 把焦点还给那张图片。
- **首页开场可以停在半屏。** 开场所有图片共用 `flight` 动画。开始滚动时，`features/landing/useHeroTransition.ts` 读取位置、大小和角度，用飞行深度和 CSS 缓动曲线求出当时的移动和放大速度。图片沿原方向减速，最多持续 200 毫秒。滚动距离决定路径如何弯向弧线，之后再卷成分类圆环。修改 `flight` 的缓动曲线时同步更新 `flightSpeed`。开场和分类之间用 `--intro-extra` 多留 75vh（手机 55vh），`heroShuffle.ts` 驱动奇偶交错扇形洗牌与随行图依次收拢，在 0.43 交接前全部落位。`heroSettle.ts` 的 `rowMotion` 和停靠逻辑共用开场滚动距离 46% 处的像素位置。滚动经过这里时，照片持续上移和收窄，越过弧线立即开始卷起。`foldProgress` 按滚动距离计算转角，中段等距转动，两端平滑变速。外侧大图先缩小，转向时给相邻照片留出空间。圆环背面的三张照片先藏在中间三张主图后方，再随折叠退向圆环后沿。两个 `.scene-anchor` 保留导航位置，里面的画面在同一段 `.scene-track` 上吸顶，滚动时不必逐帧抵消页面位移。周围图片按来时方向叠到主图周围，再由中间向两侧逐组收进背后。开场使用浏览器原生滚动，单次滚轮输入足以到达分类或回到首页时，将页面对齐到对应锚点。短距离折返立即收住，大幅折返从画面上的位置按正向长滑的速度经过弧线。换组时往回滚，圆环会接着转完剩余的角度。从开场或导览进入分类时，同一次滚动停在分类。`useSectionScroll.ts` 在动画取样前用 `createAlbumBoundary` 检查实际滚动位置。导航和照片用 `createAlbumEdge` 共同判断是否到达分类，保留锚点的小数像素。`useSectionScroll.ts` 在滚动事件里同步切换 `past-hero`，避免等待导航渲染时闪回开场。距离锚点 1 像素以内进入分类，抵达后向上回摆不超过 5 像素时保持圆环，继续上滑才展开。整个分类浏览期间都保留边界，`scrollend` 后补到的惯性位移也不能越过分类。斜滑转为竖滑时沿用同一次手势。滚到最后一项后再独立下滑才进入导览，顶栏链接、键盘焦点和历史导航可以直达后续栏目。滚轮快滚到分类后，停手约 250 毫秒再滚一格就能切到下一项。此时如果照片还在折叠，`useHeroTransition.ts` 会加速完成余下的折叠，只保留一次换组请求。圆环合拢后换组，反向滚动或跳走会取消请求。慢滚时按上一格间隔的 1.5 倍判断停顿，最短 250 毫秒，最长 500 毫秒。连续衰减的惯性按 500 毫秒过滤。折叠期间，越过边界的大滚动后第一次停手再推满 80 像素时，按正常停顿判断。连续滚动中途减速又加速也留在分类，多滚的距离不会带到下一次。反向滚动立即生效。`heroFollow.ts` 按单次滚动的距离分配动画时间。第一格没有历史节奏可参考，小步滚动也给主要位移留出至少 120 毫秒。余下最多 2.75 像素先用 64 毫秒平滑减速，再匀速衔接第二格。以开场滚动 110 像素为例，正常帧率下 160 毫秒已走完 107.25 像素，下一格到来时沿用当前位置和速度，否则在 340 毫秒内停稳。转场最后四分之一，外侧照片转向背面，滚轮第一格的主要位移最多多用 44 毫秒。最后一格到达分类时，照片沿用上一帧的速度合拢，标题横向移动的距离由剩余转角决定，刻度和箭头随照片一起落位。单格到达开场或分类边界时不额外等待。快滚时照片从当前速度平滑过渡到匀速，最后 88 毫秒减速停稳。按剩余距离计算速度，正常帧率下从最后一次输入到停稳最多约 720 毫秒。剩余距离超过两格时，即使最后一格很小，也继续沿用长滑。点击首页、分类或下箭头，或使用翻页键时，浏览器负责定位，照片沿用滚轮长滑的节奏。偶尔丢帧后分几帧逐渐追上。连续慢帧按最近两帧中较短的间隔放宽每帧上限，避免圆环长时间追赶滚动条。中途折返从照片的当前位置开始。滚轮输入按实际间隔计时，在动画帧中接手飞行。连续同向慢滚时，根据最近几格的间隔平滑换速，180 毫秒后最多保留本次位移的 15%。到预计下一格的时间还没收到输入，就在 20 毫秒内收住。没有下一格时停在实际目标，不向前预测。折叠过程中和进入分类后，每张卡片都用左、中、右三片拼出曲面，左右两片共享计算结果。分类波峰、箭头和名称用位移跟随选择，背景刻度保持不动。鼠标经过时只改变白色蒙层的透明度。开场和分类共用顶栏阴影，收拢和停在分类时关闭顶栏背后的模糊与折射。掉头时从画面上的位置折返，即使反向滚动很小也不再向前追。滚轮停靠和补帧一起完成。触摸和连续的微小触控板输入直接跟手。页面位置和画面定位始终跟随实际滚动。`heroSettle.ts` 只在沿滚动方向接近开场、弧线或圆环时微调照片，不移动页面。停靠范围取转场全程的 3%、32 像素和本次手势位移中的最小值。弧线可以完全对齐，两端只补四分之一，继续滚动时逐步消去偏移。手指还在屏幕上时不会自动归位，再次滚动可以随时打断。分类停在用户选中的合集。滚轮、触控板、竖滑和上下翻页键每次切换一项。从“经典原图”往上回到开场，从“查看分类”往下进入导览。下箭头按同一顺序前进，点击名称或顶栏仍可直达。`AlbumsSection.tsx` 切换合集时，圆环跟随分类刻度的波峰转过一张照片。旧图先散开，新图从原来的画框中依次滑入。换图顺序取决于圆环当时的朝向。中途折返时，保留当前两层照片，从各自的位置立即反向滑动，不再等待逐张错开的延迟。触控板的反向位移累计到 20 像素即可切换，轻微回弹不会让同一次滑动多走一项。键盘焦点在照片上时保留正前方的位置。`useSectionScroll.ts` 和 `wheelPush.ts` 负责分辨手势，后两节仍使用 CSS 的 `scroll-snap`。分类和导览之间由 `tourTransition.ts` 根据两个锚点的位置缩放和移动内容，圆环上移时导览视频从下方展开。滚轮翻页时从上一次停靠的锚点起步，首尾缓动，中段匀速，手指滑动时直接跟随。翻页时给导览加上 `paging`，让浏览器复用封面和文字图层。圆环只在模糊层内缩放照片，前面的登录卡片同步缩放，避免翻页中途改变模糊半径。抵达导览后用 `tourready` 通知播放器，缓冲超过 200 毫秒才挂载提示。视频首帧解码后准备隐藏画布，从导览回滚时只复制一次当前帧，暂停视频，用画布缩放淡出。翻页结束或取消时清空画布，回到导览后按原来的播放状态继续。导览和合影之间由 `lineupTransition.ts` 复用相同的缓动、防掉帧和静态帧画布（`.film-still`）逻辑，离开导览时同样冻结视频当前帧并暂停，导览向上收起淡出，合影标题两行错峰落位，奶蛙按视觉横向位置从中间向两侧依次升起并由微倾转正；回到导览停稳后派发 `tourready`，跨过 `768px` 断点或停在端点附近时清理全部临时样式与 `.paging` 类，手机端 sticky 按钮仍交给 CSS 控制。停靠、放大或开启减少动态效果时清除临时变换。改了以后先跑 `npm test`，再用真的鼠标和触控板各试一遍。用两个手指放大以后，页面随意滚。
- **首页的每一节正好一屏高。** 内容放不下时，按 `index.css` 里的 `--px` 一起缩小。手机的地址栏收起以后，多出来的高度是 `--bar`，空在每一节的底部。要加一节，就在 `features/landing/sections.ts` 里写上它的 `id` 和名字，再把它的类名加进 `index.css` 的“四节”。
- **主导航按栏目顺序切换。** `NavigationMotion.tsx` 和后台的 `PageData.tsx` 共用 `components/pageMotion.ts`。只在主动切换栏目时移动正文分组。图片、名次和话题各自控制入场。返回时保留原有焦点和滚动位置，后台等数据加载完再恢复位置。
- **访客可以随时接手滚动。** `scrollMotion.ts` 负责回顶和把操作区移进视口，组件卸载时调用返回的取消函数。收起长列表和移动焦点放在到达回调里。横向列表优先用浏览器滚动，首页圆环和大图预览在 `useRing.ts` 里处理横滑。改动后检查竖滑、短滑、取消、多指和“减少动态效果”。
- **选中的东西写在网址里。** 探索页和个人主页的搜索是 `?q=`，话题和标签是 `?tag=`，合集是 `?series=`，完整榜单是 `?all`，找回密码是 `?recover`。刷新、返回和分享以后还是原来的样子。
- **返回和刷新时，不要清空列表。** 点链接来的，从第一页重新取。返回、前进和刷新时先显示原来的图片，浏览器才能回到原来滚动到的地方。
- **连点两下时，第二下可能不算。** 半秒之内连点两下，如果第一下换掉了手指下面的东西，第二下就不算。这条规则在 `doublePress.ts` 里，对所有页面的按钮和链接都有效。分类页的话题和合集还有自己的一条，写在 `CategoriesPage.tsx` 里：连点两下只算一下，不会刚选中又放下。两个按钮轮流出现在同一个地方时，例如编辑资料里的“保存”和“关闭”，要写不同的 `key`。否则 React 会把一个改成另一个，第二下就拦不住了。

写代码时，让人也容易读懂：

- CSS 一行写一条声明。先写宽屏，再写手机（`@media (max-width: 767px)`），最后写减少动态效果（`prefers-reduced-motion`）。先看 `base.css` 里有没有现成的颜色和文字样式。
- 名称说明它是什么，例如 `.search-clear`。注释用中文，只写代码看不出来的原因。
- 按下、选中、展开这些状态，写在 `aria-*`、`data-*` 或 `disabled` 上，CSS 根据它们改变外观，例如 `[aria-pressed="true"]`。
- 网站和后台共用 `pressFeedback.ts`。鼠标用 `:active`，触摸、手写笔和键盘用 `[data-press]` 补充反馈，点击仍由浏览器触发。悬停样式放在 `(hover: hover) and (pointer: fine)` 下。禁用或忙碌时取消按压和悬停效果，键盘焦点框立即显示。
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
- **用户投稿。** 从「审核 → 用户投稿」打开 `#/review/submissions`。通过后自动关联提交账号，公开主页按收录时间显示。管理端的「点赞动态」仍只统计点赞，示例动态来自 `demo/activity.json`。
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
