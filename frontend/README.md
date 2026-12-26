# 前端（React + TypeScript + Vite）

奶蛙档案馆的前端应用，共 7 个页面路由，同时适配桌面与手机端（`< 768px`）。目前内置 40 张示例奶蛙与浏览器本地账号状态（`localStorage`），**尚未接入后端 API**。

## 启动与构建

在 `frontend/` 目录下安装依赖后即可开发或构建：

```sh
cd frontend
npm install
npm run dev       # http://127.0.0.1:5173/（已配置 /api/v1 -> 127.0.0.1:8000 代理）
npm run typecheck # TypeScript 类型检查（tsc --noEmit）
npm run build     # 类型检查并打包到 frontend/dist/
```

页面还没有接入 API，所以只启动前端就能看到全部内容。

## 路由与页面

为兼容原型阶段的 `.html` 链接，所有路由同时支持无后缀路径和 `.html` 别名：

| 页面 | 路由 | 组件 |
| --- | --- | --- |
| 首页 | `/`、`/index.html` | [LandingPage.tsx](./src/pages/LandingPage.tsx) |
| 探索 | `/explore`、`/explore.html` | [ExplorePage.tsx](./src/pages/ExplorePage.tsx) |
| 分类 | `/categories`、`/categories.html` | [CategoriesPage.tsx](./src/pages/CategoriesPage.tsx) |
| 排行 | `/ranking`、`/ranking.html` | [RankingPage.tsx](./src/pages/RankingPage.tsx) |
| 个人主页 | `/profile`、`/profile.html` | [ProfilePage.tsx](./src/pages/ProfilePage.tsx) |
| 登录 | `/login`、`/login.html` | [LoginPage.tsx](./src/pages/LoginPage.tsx) |
| 注册 | `/signup`、`/signup.html` | [SignupPage.tsx](./src/pages/SignupPage.tsx) |

## 哪些是示例

- **图片。** 一共 40 张，写在 `src/data/pictures.ts` 里。图片详情里的出现时间、收录时间和作者不是真实资料。
- **账号。** 有两个。`/profile` 是访客自己的，第一次打开网站时用的就是它。`/profile?demo` 是示例账号“奶蛙君”，登录以后用的是它。打开其中一个地址，整个网站就换成那个账号。
- **登录、注册和找回密码。** 只检查有没有填好，填写的内容不会发送。注册只保存昵称，以前的点赞和资料都留着。
- **点赞和资料。** 存在浏览器里，换页面或刷新以后都还在。清除浏览器里这个网站的数据，就能恢复原样。

## 目录结构

```text
frontend/
├── index.html                  # Vite 单页入口
├── package.json                # React 19、React Router 7、Hazeglow、Vite、TypeScript
├── tsconfig.json               # 严格模式 TypeScript 配置
├── vite.config.ts              # 开发服务器与 /api/v1 代理配置
├── public/
│   ├── images/                 # 全部静态图片与 SVG logo
│   └── video/                  # 首页导览演示视频（桌面 / 手机）
├── src/
│   ├── main.tsx                # React 挂载入口与全局/页面样式引入
│   ├── App.tsx                 # 路由配置、全局图标雪碧图与图片详情弹窗
│   ├── data/
│   │   ├── pictures.ts         # 40 张示例奶蛙、分类页的话题与合集、搜索/筛选/排序/相关推荐逻辑
│   │   └── visitor.ts          # 访客与示例账号状态（useVisitor React hook + localStorage）
│   ├── components/
│   │   ├── Icon.tsx            # SVG 图标雪碧图与 <Icon /> 组件
│   │   ├── AppShell.tsx        # 共用桌面顶栏、搜索框与手机底部导航
│   │   └── PictureDetailModal.tsx # 全局图片详情弹窗（分享/复制 PNG/保存/下拉关闭）
│   ├── features/
│   │   ├── landing/            # 首页开场、滚轮切合集、3D 圆环（拖拽和键盘）、7 步视频导览、合影
│   │   ├── auth/               # 登录/注册共用的 9 只奶蛙眼神追踪、表单校验与密码强度条
│   │   ├── categories/         # 分类页的两排话题（趋势）和横着滑的合集
│   │   ├── ranking/            # 排行榜领奖台 Hazeglow WebGL2 背景钩子
│   │   └── profile/            # 个人主页空状态动画与多屏编辑资料弹层
│   ├── pages/                  # 7 个路由页面组件
│   └── styles/                 # base / layout / detail 全局样式及各页作用域样式
├── naiwa.ts                    # API 客户端，页面还没有用它
├── smoke.mjs                   # 连着 Mock API 测试 naiwa.ts
└── design_system.md            # 颜色、字体、间距与组件规范
```

## 改页面时要知道的

- **打开图片用普通链接。** 写 `<a href={picture.href}>`，不要用 `navigate`。图片是否打开只看网址里的 `#NW-000029`，这样返回会关掉图片，`#` 前面的搜索和分类也都留着。
- **选中的东西写在网址里。** 探索页的搜索是 `?q=`，话题和标签是 `?tag=`，合集是 `?series=`，完整榜单是 `?all`。刷新、返回和分享以后还是原来的样子。只有个人主页里的搜索不写进网址。
- **点赞就是收藏。** 点过赞的图片都在个人主页里，没有另外的收藏。以前只收藏过的图片，现在也算点过赞。
- **连点两下时，第二下可能不算。** 半秒之内连点两下，如果第一下换掉了手指下面的东西，第二下就不算。这条规则在 `PictureDetailModal.tsx` 里，对所有页面的按钮和链接都有效。分类页的话题和合集还有自己的一条，写在 `CategoriesPage.tsx` 里：连点两下只算一下，不会刚选中又放下。两个按钮轮流出现在同一个地方时，例如编辑资料里的“保存”和“关闭”，要写不同的 `key`。否则 React 会把一个改成另一个，第二下就拦不住了。
- **换话题的图片。** 分类页的话题和合集封面都在 `src/data/pictures.ts` 里，改 `TREND_ROWS` 和 `COLLECTIONS` 就行。

写代码时，让人也容易读懂：

- CSS 一行写一条声明。先写宽屏，再写手机（`@media (max-width: 767px)`），最后写减少动态效果（`prefers-reduced-motion`）。先看 `base.css` 里有没有现成的颜色和文字样式。
- 名称说明它是什么，例如 `.search-clear`。注释用中文，只写代码看不出来的原因。
- 按下、选中、展开这些状态，写在 `aria-*`、`data-*` 或 `disabled` 上，CSS 根据它们改变外观，例如 `[aria-pressed="true"]`。
- 行内的 `style` 只放运行时才算得出来的值，例如手指点在图片的哪里。

## 从设计工具重新导出

设计工具导出的是静态 HTML，桌面和手机各一份。只把改动的地方抄进对应的组件和样式，不要整个替换，否则手机布局和页面之间的链接会丢失。

网站只放奶蛙的图片。导出包里的 `naiwa-02.webp` 和 `naiwa-33.webp` 至 `naiwa-41.webp` 已换成 `naiwa-42.webp` 至 `naiwa-51.webp`，不要再放回来。

`public/images/` 里的图片都压缩过，导出包里的没有。所以只拿新增或改过的图片，不要整个覆盖。

## 接入 API

按 [API 文档](../docs/API.md) 调用 [naiwa.ts](./naiwa.ts)。在 `src/` 里直接引用它，不要复制，因为接口改动时只更新这一份。本地服务地址用 `http://127.0.0.1:8000/api/v1`，同源代理用 `/api/v1`。每个页面共享一个客户端实例，跨页面保持同一个浏览器 Cookie。联调时统一使用 `127.0.0.1` 以确保访客 Cookie 生效。

在 VS Code 的 Tasks: Run Task 选择 `Naiwa: API (PostgreSQL)` 使用真实数据，或 `Naiwa: API (Mock)` 使用 24 张测试图片。二者选一，client 与 API contract 相同。

Phase 3.2 注册、登录、Recovery Code 及头像参见 [User System](../docs/ACCOUNTS.md)。未登录时三个点赞操作均返回 401。

账号展示用 `data.display_name`（如 `小蛙#2`），编辑时用原始 `username`，登录用数字 ID。注册、改密、重置的新密码为 6–15 个字符，登录和当前密码输入框需兼容旧密码（最长 128 个字符）。
