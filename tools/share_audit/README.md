# 分享地址与网页预览

检查浏览器复制出的公开地址。手机的[分享按钮](../../frontend/src/features/picture/PictureButtons.tsx)发送 PNG 文件，系统分享面板和聊天软件生成的卡片不在检查范围内。

## 在仓库根目录运行

需要 Git、Node.js 24、Python 3.11、前端依赖和 Chromium。以下命令在 VS Code Terminal 已激活的虚拟环境中执行。没有环境时，可用 `uv venv --python 3.11 .venv` 在空闲路径创建，再用 Bash 的 `source .venv/bin/activate` 激活。

依赖准备只需执行缺少的步骤。此阶段可能联网。

```sh
uv pip install -r backend/requirements-dev.txt playwright==1.56.0
npm --prefix frontend ci
python -m playwright install chromium
```

```sh
python -IB tools/share_audit/audit.py
python -B -m tools.share_audit.check_snapshots
python -B -m unittest discover -s tools/share_audit
```

使用系统 Chromium 时可跳过浏览器下载，前两条命令末尾加 `--chromium /usr/bin/chromium`。检查器将 JSON 写到终端。每行 `errors` 为空表示地址恢复、目标 API 状态和不可见内容检查通过。错误或检查未完成时以非零状态退出。可选 metadata 和同标签页恢复时短暂出现的旧标题单独记录。在全新上下文中，若不可见图片在 404 到达前重现库中已有的图片标题，检查会失败。

`check_snapshots` 用同一套页面采集和判定逻辑单独跑 6 张本地合成页面。检查下架图在站点标志之后或 Open Graph 中残留，以及预载或隐藏的原图请求成功、可见图片却选中 640 预览的情况。仅有标志的错误页和正常原图是两个对照。该命令不启动真实服务，不计入下文的 16 次导航。

## 读报告

- `spa` 对比导航响应的 `raw` 和执行 JavaScript 后的 `dom`。每行保留文档状态、请求路径、最终地址、页面标题、主标题、description、canonical、Open Graph、robots、首张图片链接与详情主图。公开图片要求唯一可见的主图解码成功，核对该元素的 `currentSrc` 是否为同源、对应编号的原图地址。预加载成功或 HTML 的 `src` 正确都不足以通过。旧链接的 hash 只在浏览器里，首次请求为 `/`，刷新时请求替换后的详情路径。
- 对找不到的图片，主图区以外还检查正文图片的 `src`、`currentSrc`、alt、加载状态和 Open Graph。正文按目标编号识别 API 路径和 Demo 文件（如 `/images/naiwa-03.webp`），允许无关站点标志。分享卡片引用其他编号的图库图片也会报错。
- 下架前看过的详情可能还保留相关图片列表。`before404.bodyImages` 也记录这些图片，两帧之后已完成的请求数量会随浏览器负载变化。复测时按目标编号对照 `oldBefore404`、最终 DOM 和接口响应，避免把其他编号的缩略图计作下架图。
- `api` 按 URL 保留临时 Demo API 的各次响应状态。目标详情必须符合预期，图片如有请求则逐次核对。编号格式不合法时不需要查询。文档按静态 SPA 导航回退到构建出的 `index.html`，其 200 不能证明图片存在。`files` 直接查构建目录中的 robots.txt 和 sitemap.xml，排除同名地址回退成 HTML 的假阳性。
- `workerWithAssetStub` 在 Node 中显式调用仓库的 [Worker](../../edge/worker.mjs)，只给它一个返回同一份 HTML 的内存 ASSETS。记录委派路径、状态和响应体是否一致。[wrangler.toml](../../wrangler.toml) 使用 single-page-application，优先经过 Worker 的规则只有 API、Admin 和内部路径。实际平台的导航和资源匹配没有在这里运行，不能由此认定每个请求都经过 Worker。API 检查也没有经过边缘缓存。
- `warm-removed` 先访问公开图片，在同一标签页刷新成功后把该行标记为下架。再连续刷新两次，等本地 API 给出 404，暂时扣住详情响应，等详情页挂载并经过两个动画帧，记录 `before404`，随后交付真实 404 并检查最终 DOM。`oldBefore404` 将旧文字、主图引用和实际载入的主图区分开。`removed` 用全新匿名上下文访问同一地址作对照。缺失、待复核和下架图片均在相同的 404 交付时点采样。`image-link` 表示页面引用了图片地址，只有 `loaded-picture` 才表示浏览器取得了可用图片。

检查器用 [Demo 启动器](../demo_preview/run.py) 的隔离逻辑复制受 Git 跟踪的文件，只在临时目录生成 Vite production 构建和 SQLite 图库。每种地址用新的 browser context。页面 GET 由 Playwright 本地拦截，API 由 HTTPX ASGITransport 直接调用，外部请求和写操作被阻止。没有监听端口。Playwright 路由关闭浏览器 HTTP 缓存，保留页面自己的 sessionStorage。没有测试线上网站、第三方抓取、缓存 TTL 或搜索收录。

## 基线与建议

本地基线 `ff05824`，Node.js 24.22.3，Python 3.11.18，Playwright 1.56.0，Chromium 156.0.8078.79。16 次导航的原始标题均为「奶蛙档案馆」。显式调用 Worker 的 6 个不同路径都把同一路径交给 ASSETS，原样返回本地 HTML。

| 地址或状态 | 本地观察 |
| --- | --- |
| `/` 和 `/explore` | DOM 标题分别为「奶蛙档案馆」和「奶蛙档案馆 — 探索」 |
| `/picture/NW-000003` 和 `/#NW-000003` | 直达与刷新共 4/4 次恢复「海边双笑奶蛙」，正确原图均解码 |
| `NW-000000` | 两次均显示找不到，未请求该编号的详情 |
| 缺失 `NW-999999`、待复核 `NW-000004`、已下架的 `NW-000003` | 共 8 次，详情、640 预览和原图全部 404，最终 DOM 均显示找不到，未见旧标题或主图 |
| 下架后在原标签页刷新 | 两次均在详情 404 交付前恢复旧 title、h1 和 alt。两个图片 URL 仍被引用，但均未成功载入 |
| 下架后用全新上下文打开同一地址并刷新 | 相同时点的两次检查均只见编号，未见旧名称。两个图片 URL 也都被引用，均未成功载入 |

**优先处理同标签页旧标题。** [store.ts](../../frontend/src/data/store.ts) 在离开页面时保存记录。[usePicture](../../frontend/src/data/pictures.ts) 先提供上次的记录，收到明确 404 后隐藏当前详情，保存的记录仍可能在下一次刷新时恢复。[PicturePage](../../frontend/src/pages/PicturePage.tsx) 在这段时间用旧名称更新页面标题。建议访问详情时在可见性确认前只展示编号，收到明确 404 后同步失效该编号的内存和存档记录。需保留正常返回列表的滚动恢复，并单独决定断网时的提示。本次仅在有访问记录的原标签页复现。

**静态页面可选项。** 原始 HTML 和稳定 DOM 均未见 description、canonical、Open Graph 或 robots meta。构建中也未见 robots.txt 和 sitemap.xml。可以按品牌需要补站点简介和通用预览图。缺少这些项目本身不判为故障，不宜给所有详情写同一条首页 canonical。

**逐图预览需服务端支持。** 如果要求不执行 JavaScript 的客户端也能读出公开图名和预览图，可为详情配置明确的 Worker 路由、SSR 或生成对应 HTML。先按公开可见性核对编号，再输出标题、图片 URL、canonical 和状态。下架时清理旧预览，未确认可见时不输出图片资料。如需 sitemap，只纳入公开且可索引的规范地址。
