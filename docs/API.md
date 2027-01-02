# 奶蛙档案馆 · 前端 API 接入指南

**v1.3.0 · Phase 4.1D**　[OpenAPI 3.1](./openapi.json) · [TypeScript 客户端](../frontend/naiwa.ts) · [静态样例](./mock/all.json) · [项目启动说明](../README.md)

共 36 个操作。本文介绍图库和公开主页，另见 [账号及头像操作](ACCOUNTS.md) 和 [完整清单](API-QUICKSTART.md)。本人点赞、取消点赞和查看自己的完整点赞记录均需登录。Mock 提供 24 张示例图片和 2 个头像。

公开 API 写请求的 JSON 仅接受单层对象，正文最大 32 KiB。查询字符串编码后最大 16 KiB，重复筛选可用 `tag`、`exclude_tag`，其他参数各传一次。详见 [Input Validation 与数据库权限](SECURITY.md)。

## 1. 选择接入方式

**只做页面时**，将 [mock 目录](./mock/) 整个复制到前端项目的 `public/mock/`。启动前端自己的开发服务器即可。以下代码假设静态资源挂在站点根路径。

```ts
const first = await fetch('/mock/page-1.json').then(r => r.json())
const cards = first.data.map((item: { id: number }) => ({
  ...item,
  liked: first.liked_ids.includes(item.id),
  src: '/mock/images/' + item.id + (item.id % 2 ? '.jpg' : '.png'),
}))
```

奇偶编号只用于定位静态样图。接入 API 后统一调用图片接口，不拼文件后缀。静态 JSON 是固定快照，不会根据请求参数改变。需要交互时使用下面的本地服务。

**调试筛选、无限滚动和点赞时**，按 [README](../README.md) 在 VS Code 启动 FastAPI。选择 `Naiwa: API (PostgreSQL)` 对接本机图库，选择 `Naiwa: API (Mock)` 复现文档样例。两个 task 使用相同 base URL，同一时间只启动一个。打开 [Swagger UI](http://127.0.0.1:8000/docs) 可以直接试请求。也可以把 [openapi.json](./openapi.json) 导入支持 OpenAPI 3.1 的工具，设置服务器根地址为 `http://127.0.0.1:8000`。路径已含 `/api/v1`。

把 [naiwa.ts](../frontend/naiwa.ts) 复制到前端项目。以下示例使用同一个客户端实例，执行环境为浏览器。

```ts
import { createNaiwa } from './naiwa'

export const api = createNaiwa('http://127.0.0.1:8000/api/v1')
// 若开发服务器已将 /api 代理到本地服务，可直接用 createNaiwa()
const [latest, hot, tags] = await Promise.all([
  api.list({ limit: 20 }),
  api.list({ sort: 'likes', limit: 5 }),
  api.tags(),
])
const firstImage = latest.data.length ? api.image(latest.data[0].id, 640) : null
const hotTags = tags.data.slice(0, 5)
```

真实 API 默认读取本机 PostgreSQL 和 storage/postgres，空图库返回空数组。导入、修改标签和点赞均会持久化。Mock API 使用临时 SQLite，重启恢复初始值。Mock 使用独立的 naiwa_mock_session Cookie。切换模式时关闭旧页面，重新打开首页。

## 2. 页面与接口速查

正式服务只接受 HTTPS。写请求须携带允许的 `Origin`。账号表单使用 JSON，最大 32 KiB。注册、改密和重置时新密码为 6 到 128 个字符，旧密码仍可用于登录和身份验证。详见[账号配置和限流](ACCOUNTS.md#配置及上线边界)。

`GET /avatars` 的 `data` 列出可选的官方头像。仅当同级字段 `allow_custom_avatar` 为 `true` 时，客户端才显示上传入口。上传使用二进制，最大 5 MiB。默认关闭上传，`PUT /me/avatar` 返回 `403 FORBIDDEN`。

以下路径一律相对于 `/api/v1`。成功返回 `200`。除图片文件外，响应都是 UTF-8 JSON。下表的图库请求都无需请求体，路径中的 `{id}` 替换为正整数。

| 页面或动作 | 方法与路径 | 客户端 | 成功响应 |
| --- | --- | --- | --- |
| 首页、搜索、筛选、总榜 | `GET /memes` | `api.list(query)` | `Page` |
| 探索页相似图片 | `GET /explore-neighbors` | `api.exploreNeighbors()` | `ExploreNeighbors` |
| 详情 | `GET /memes/{id}` | `api.detail(id)` | `Detail` |
| 预览、原图、下载 | `GET /memes/{id}/image` | `api.image(id, size, download)` 生成 URL | 二进制 |
| 相关推荐 | `GET /memes/{id}/related` | `api.related(id, page)` | `Page` |
| 投稿人与公开点赞 | `GET /memes/{id}/people` | `api.picturePeople(id)` | `PicturePeople` |
| 图片评论与回复 | `GET /memes/{id}/comments` | `api.comments(id, order, offset, focus)` | `Discussion` |
| 消息通知 | `GET /me/notifications` | `api.notifications({before, limit, category, unread_only})` | `Inbox` |
| 标记已读 | `POST /me/notifications/read` | `api.readNotifications({id})` 或 `api.readNotifications({through, category})` | `Success` |
| 发送评论或回复 | `POST /memes/{id}/comments` | `api.addComment(id, text, replyToId)` | `CommentView` |
| 评论作者的自定义头像 | `GET /comments/{id}/avatar` | `api.commentAvatar(id)` | PNG |
| 评论赞踩 | `PUT /comments/{id}/vote` | `api.voteComment(id, choice)` | `likes` 和 `choice` |
| 删除本人评论或回复 | `DELETE /comments/{id}` | `api.deleteComment(id)` | `Success` |
| 公开主页 | `GET /users/{id}` | `api.publicProfile(id, {tab, include_comments, limit, cursor})` | `PublicPage` |
| 公开自定义头像 | `GET /users/{id}/avatar` | `api.publicAvatar(id)` 生成 URL | PNG |
| 边打字边猜搜索词 | `GET /suggestions` | `api.suggestions(q)` | `Suggestions` |
| 全部标签、热门标签 | `GET /tags` | `api.tags()` | `Facets` |
| 系列 | `GET /series` | `api.series()` | `Facets` |
| 分类页的标签、系列及封面 | `GET /categories` | `api.categories()` | `Categories` |
| 已点赞列表 | `GET /me/likes` | `api.liked(page)` | `Page` |
| 提交图片 | `POST /me/submissions` | `api.submitPicture(file)` | `Submission` |
| 我的投稿 | `GET /me/submissions` | `api.submissions(before, focus)` | `SubmissionHistory` |
| 点赞 | `PUT /memes/{id}/like` | `api.setLiked(id, true)` | `LikeResult` |
| 取消点赞 | `DELETE /memes/{id}/like` | `api.setLiked(id, false)` | `LikeResult` |

### 通用数据类型

```ts
type Meme = {
  id: number              // 从 1 起，按收录顺序递增，允许缺号
  tag: string[]           // 去重，允许 []，字段名为单数 tag
  series: string | null   // 最多一个系列，无系列时固定返回 null
  likes: number           // 含历史点赞的总数，整数且 >= 0
}
type MemeResponse = Meme & {
  name: string | null     // 可重名，去首尾空白后 1–40 字符，未命名时为 null
  width: number           // 原图像素，按 EXIF 显示方向计算
  height: number
  created_at: string      // ISO 8601 UTC 收录时间
}
type Page = {
  data: MemeResponse[]
  liked_ids: number[]     // 仅本页中当前用户已点赞的 ID
  total: number           // 当前条件下的总数，不是本页长度
  next_cursor: string | null
}
type ExploreNeighbors = { pairs: Record<string, number[]>; matched: number; total: number; ready_ids?: number[] | null }
type Detail = { data: MemeResponse; liked_ids: number[] }
type Facets = { data: { name: string; count: number }[] }
type Category = { name: string; count: number; covers: number[] }
type Categories = { tags: Category[]; series: Category[] }
type LikeResult = { data: { id: number; liked: boolean; likes: number } }
```

响应里上面的键都必有。避免用 `likes > 0` 推断自己点过赞。列表可将 `liked_ids` 转为 `Set` 查找。系列为 `null` 时隐藏系列入口。图片 URL 从 ID 推导。TypeScript client 保留四字段的 Meme 供旧缓存使用。所有图片 Response 对象统一为 MemeResponse，未命名时显示编号。可用原图宽高预留空间。替换原图会更新尺寸，保留名称和收录时间。请勿用收录时间推断首次出现时间。

## 3. 列表、搜索、筛选与排行

[![搜索向日葵后，Mock 接口返回编号 9。页面再按编号请求原图，接口查找记录并读取图片文件。](diagrams/api.svg)](diagrams/api.svg)

以 Mock 里的“向日葵奶蛙”为例，先请求 `GET /api/v1/memes?q=向日葵`，从结果中取出 `id` 为 `9` 的记录。要显示原图，再请求 `GET /api/v1/memes/9/image`。列表只返回图片信息，图片接口才返回文件。

### 图片评论与回复

登录后提交 JSON，正文 `text` 去掉首尾空白后为 1 到 300 个字符。回复时加上 `reply_to_id`，值为同一张图下已通过的评论或回复编号。每个账号、每个来源每分钟各限 10 次。作者由当前会话确定。返回 `pending` 表示等待审核，`rejected` 表示未通过，这两种状态仅本人和本机管理端可见。只有 `approved` 可公开展示、回复或投票。

列表中的 `data` 先列主评论再列其回复。`root_id` 为所属主评论编号，主评论自身为 null。回复另一条回复时 `reply_to` 为被回复者昵称。按 `order=hot`（默认，赞数优先）或 `order=new`（最新优先）查询，本人的主评论置顶。每次返回最多 20 条主评论和各自的回复。用 `next_offset` 作为下一次的 `offset`，为 null 时结束。`total` 只统计当前访问者可见的评论和回复。

评论区展示昵称、头像，点头像或昵称进入 `/user/{id}`，主页是否开放仍由本人决定。自定义头像按可见评论编号读取，官方头像按 `author.avatar_id` 读取。删除主评论会清除整组回复，删除单条回复只清除该条和其他回复对它的引用。投票参数 `choice` 为 `up`、`down` 或 null（取消），每个账号只保留一个选择，和图片点赞分开。

从主页或消息打开 `/picture/NW-000029?comment=123` 时，列表请求带 `focus=123`。目标可以是该图下已通过的发言，或登录用户本人被退回的发言（含 `reason`），所在主评论和回复整组排在最前面，后续翻页保留相同的 `focus`。目标已删除、无权查看或属于其他图片时按普通顺序返回，网站提示找不到该发言。

### 消息通知

登录后可查询自己的站内消息，接收消息无需公开主页。评论审核通过时，主评论通知当时的投稿人，回复只通知直接被回复的发言者。自己发给自己、没有收件人、待审或退回的发言均不产生互动通知。投稿、评论和回复审核完成时另发一条结果给作者，升级前已审核的内容和已有点赞不补发。

`GET /me/notifications?category=all` 返回 `user_id`、当前分类的未读总数 `unread`、消息列表 `data` 和下一页的 `next_before`。按消息编号倒序，默认 20 条，最多 50 条。翻页时将 `next_before` 传给 `before`，值为 null 时结束。只查未读数时传 `limit=0`。

`category` 可选 `all`（全部）、`likes`（点赞）、`comments`（评论和回复）、`reviews`（审核结果）。任一分类都能叠加 `unread_only=true`。服务端先筛选再分页，翻页时保留筛选条件。导航红点用 `category=all&limit=0`。为兼容旧客户端，省略 `category` 时默认只含评论和回复，`include_likes` 和 `include_reviews` 分别决定是否包含点赞和审核结果。显式传入分类时忽略这两个旧选项。

互动消息含 `id`、类型 `kind`、作者 `author`、正文 `text`、图片编号 `meme_id` 和名称 `name`、发言编号 `comment_id`、通知时间 `created_at` 和已读状态 `read`。

| kind | 收件人 | 点击去向 |
|---|---|---|
| `submission` | 收到主评论的投稿人 | 新评论 |
| `reply` | 被直接回复的发言者 | 新回复 |
| `submission_like` | 被点赞图片的投稿人 | 图片详情，`text` 和 `comment_id` 为 null |
| `comment_like`、`reply_like` | 被点赞的评论或回复的作者 | [定位被点赞的发言](#图片评论与回复) |
| `submission_review` | 投稿人 | 已收录图片，无可用图片时定位到自己的投稿记录 |
| `comment_review`、`reply_review` | 发言人 | 定位到本人通过或退回的发言 |

审核结果没有 `author`，增加 `outcome`（`approved` 或 `rejected`）、`reason`（仅退回时有值）和 `submission_id`。投稿结果带投稿编号，`text` 和 `comment_id` 为 null。退回、下架或更换投稿人后，`meme_id` 和 `name` 为 null。发言结果带 `text` 和 `comment_id`，`submission_id` 为 null。

点赞通知按最新的公开设置决定身份。只有点赞人同时公开主页和喜欢列表，`author` 才提供公开资料，自定义头像走 `GET /users/{id}/avatar`。否则 `author` 为 null，界面显示「有人」。重复点赞不会增加消息或重置已读状态，取消点赞或改为踩会撤销通知。重新点赞视为一次新操作。

`POST /me/notifications/read` 提交 `{"id": 123}` 标记单条，或提交 `{"through": 123, "category": "likes"}` 标记截至该条的所有可见点赞消息。批量操作沿用列表的分类，编号必须来自本人该分类的消息列表。其他分类和此后收到的消息保留未读状态。重复操作、消息已移除或编号不属于本人都返回成功，不改变其他人的记录。删除发言会同时删除对应通知。图片隐藏、投稿归属解除或回复对象删除后，对应互动消息不再显示，也不计入未读数。

### 用户投稿

两个接口都要求登录，使用当前会话识别投稿人。上传用 `Content-Type: application/octet-stream`，请求体是一张不超过 5 MiB 的静态 JPEG 或 PNG，最多 1200 万像素，长边不超过 8192 像素。服务器按图片内容解码、校正方向并去除元数据。格式或尺寸无效返回 422，上传过大返回 413，重复图片返回 409。每个账号最多同时待审 10 张，同一来源或账号每分钟最多提交 10 次，超限返回 429。

成功返回 200 和投稿记录。`id` 是投稿编号，和收录编号相互独立。待审时 `status` 为 `pending`，本人能看到小图 `thumbnail`。通过后为 `accepted`，只有图片仍在展示且仍属本人时才返回 `meme_id` 和当前名称。退回时为 `rejected`，`reason` 给出原因。审核完成后清除暂存图和小图。`created_at` 为投稿时间，`reviewed_at` 为处理时间。`GET /me/submissions?focus=123` 在首页优先返回本人的指定记录，后续翻页保留 `focus` 避免重复。其余记录按投稿编号倒序，每次最多 20 条，下一页用 `?before=` 加上 `next_before`，为 null 时结束。

### 公开主页

`GET /users/{id}` 用数字编号查找。未公开、已注销或不存在的用户均返回 404。返回的 `profile` 包含编号、昵称、头像信息、简介、可见投稿数 `posts`、这些投稿的累计获赞 `received` 和公开喜欢数 `likes`。喜欢列表未公开时，`likes` 为 null，动态里也不含点赞。自定义头像使用 `GET /users/{id}/avatar`，每次读取都重新检查公开状态。

`tab` 可选 `feed`（默认）、`post` 或 `like`。访问未公开的喜欢列表返回 404。每条 `data` 记录包含 `kind`、UTC 时间 `at` 和 `picture`。网站用 `tab=feed&include_comments=true` 同时获取投稿、公开点赞和已通过的评论与回复。省略 `include_comments` 时保留原有投稿、点赞两种动态。投稿和喜欢两个栏目不混入评论。

发言动态的 `kind` 为 `comment`，另含 `comment_id`、`text`、`is_reply` 和被回复者昵称 `reply_to`。原回复删除后，仍可根据 `is_reply` 识别回复，昵称为 null。按收录、点赞或发言时间倒序，同一时间按图片编号降序、投稿优先、点赞其次、评论编号降序排列。下架和已合并的旧编号不展示。每页默认 20 条，最多 50 条。`next_cursor` 为 null 表示结束，切换用户、栏目、评论选项或喜欢可见性后应从头查询。`liked_ids` 始终指当前访客自己点过赞的图片。

`GET /memes/{id}/people` 返回 `contributor` 和 `likers`。没有归属或投稿人未公开主页时，前者为 null。后者仅含同时公开主页和喜欢列表的最近 8 人，同一时刻按用户编号降序。各条目只含 `id`、`nickname`、`avatar_id` 和 `has_custom_avatar`。图片的总点赞数包括未公开的点赞。

### GET /explore-neighbors

无参数，公开只读。探索页打开时请求，重建期间按需复查。返回当前图库的相似图片编号对，供客户端按实际列宽排布。此接口不改变列表的顺序或游标。

- `pairs` 的键是图片编号的十进制字符串，值是相似图片的编号数组。每对只返回一个方向，客户端应双向检查。
- `matched` 是从主缓存、恢复文件或已验证批次取得可用特征的图片数，`total` 是参与排布的在架图片数。没有共用模型特征的图片可以通过缩略图比较补充，详见[探索页排布](EXPLORE-LAYOUT.md)。
- 两份文件都缺失时，真实图库会在后台重建恢复文件。重建时 `ready_ids` 是已完成相互比较的编号，包括没有相似图的图片。空数组表示第一批尚未就绪。首屏可以先显示已核对的连续图片，之后按整页追加。字段缺省或为 null 时不限制分页。
- 示例图库和 Mock 均不读取真实特征。[Mock 响应](mock/explore-neighbors.json)的编号表为空，两项计数均为零。

### GET /memes

| 查询参数 | 类型与默认值 | 规则 |
| --- | --- | --- |
| `q` | 可选字符串 | 去首尾空白后 1–80 字符。旧版纯 ASCII 数字精确查 ID，前导零可忽略。其余按完整搜索词在图片名称、任一标签或系列名中做子串匹配，忽略英文大小写 |
| `ask` | 可选字符串 | 访客写的原话，去首尾空白后 1–80 字符。以下描述适用于旧请求。[搜索模型](SEARCH.md)找到的图片排在最前面，最像的在前，不受其他条件和 `sort` 影响。纯数字是编号，不问模型。后面是符合其他条件的图片，不重复。没有 `q`、`tag` 和 `series` 时，后面是名称、标签或系列名包含 `ask` 的图片。没有启动模型时，和不传 `ask` 一样，只看其他条件 |
| `tag` | 可选，可重复 | 每项去首尾空白后 1–40 字符，最多传 10 项。精确匹配，默认全部满足，重复值不改变结果 |
| `mode` | 默认 `legacy` | [Search Core](SEARCH.md#search-core) 另提供 `text` 和 `hybrid` |
| `tag_mode` | 默认 `all` | `any` 满足任意一个 tag 即可 |
| `exclude_tag` | 可重复，最多 10 项 | 名称长度同 tag，出现任一项就排除 |
| `min_likes` / `max_likes` | 可选整数 | 总赞数闭区间，可单独使用，范围 0–2147483647 |
| `added_after` / `added_before` | 可选日期 | 收录日闭区间，可单独使用，北京时间 UTC+8，格式 YYYY-MM-DD |
| `series` | 可选字符串 | 单个系列精确匹配，去首尾空白后 1–40 字符。省略表示所有系列，也包含无系列图片 |
| `sort` | 旧版默认 `newest` | `newest` 按 ID 降序，`oldest` 按 ID 升序，`likes` 按点赞数降序，同票按 ID 降序。`relevance` 按相关性降序，同分时先看模型次序，再按 ID 降序。新版有词时省略排序默认 `relevance` |
| `limit` | 整数，默认 20 | 每页 1–50 条 |
| `cursor` | 可选字符串 | 首次省略。后续透传上次的 `next_cursor`，长度 1–256 |

**旧请求**中 `q`、`tag`、`series` 取交集，`ask` 的模型结果优先且可跨越筛选条件。**新版请求**使用 `mode=text` 或 `mode=hybrid`，所有结果必须满足显式 Filter，手动选择的排序作用于整个结果集。文字匹配可忽略空格和常用标点，同时保留跨字段多词 AND。文字未命中时可用在架 Tag 和 Series 拆分连续中文，词序与间距仅影响 relevance。精确筛选仍按原值比较。只新增 `sort=relevance` 也会启用新版匹配规则。有任一非默认扩展 Filter 时，即使沿用 legacy，模型命中也需要符合所有 Filter。详见 [调用示例与排序规则](SEARCH.md#search-core)。

无输入时省略参数，避免发送空字符串或字面量 `null`。用 `URLSearchParams.append('tag', value)` 分别追加每个标签，避免逗号拼接或 `tag[]`。以下示例为可读形式，发出请求时由客户端编码中文。

| 用途 | 请求示例 | 初始样例结果 |
| --- | --- | --- |
| 首页 | `GET /memes?limit=2` | #24、#23 |
| 总榜 | `GET /memes?sort=likes&limit=2` | #3、#1，同为 128 赞 |
| 精确编号 | `GET /memes?q=001` | #1 |
| 图片名称 | `GET /memes?q=向日葵` | #9 |
| 模糊搜索 | `GET /memes?q=黑板` | #22、#17、#5、#1 |
| 组合筛选 | `GET /memes?tag=经典&series=画廊&sort=likes` | #4、#9 |
| 双标签 | `GET /memes?tag=经典&tag=艺术` | #9、#4 |

最后一个请求返回 [filtered.json](./mock/filtered.json)。

```json
{
  "data": [
    {"id": 9, "tag": ["经典", "艺术", "大笑"], "series": "画廊", "likes": 82, "name": "向日葵奶蛙", "width": 900, "height": 600, "created_at": "2026-01-01T00:08:00Z"},
    {"id": 4, "tag": ["经典", "艺术"], "series": "画廊", "likes": 120, "name": null, "width": 480, "height": 360, "created_at": "2026-01-01T00:03:00Z"}
  ],
  "liked_ids": [],
  "total": 2,
  "next_cursor": null
}
```

无匹配结果返回 `200` 和 [空页](./mock/empty.json)。请求不存在的详情编号时返回 `404`。

### 游标分页

`GET /memes`、`GET /me/likes` 和 `GET /memes/{id}/related` 共用 `limit` 和 `cursor`。列表以外的两个接口只接收这两个查询参数。只用 `next_cursor === null` 判断到底。

```ts
const query = { tag: ['经典', '艺术'], limit: 1 }
const first = await api.list(query)
if (first.next_cursor !== null) {
  const more = await api.list({ ...query, cursor: first.next_cursor })
  // 首次得到 #9，下一页 #4
}
```

- 不解析或自行构造游标。翻页时保留原查询。切换页面、关键词、标签、系列、排序后从第一页重取，丢弃旧请求的延迟结果。
- 翻页期间可按 ID 去重。总榜和已点赞列表会随点赞变化，修改后建议刷新第一页。游标失效时收到 `422 INVALID_CURSOR`，清空旧游标后从第一页重试一次。
- 搜索模型返回的在库图片或顺序变化时（包括模型超时），上一次搜索的游标也会失效。
- `liked_ids` 只覆盖对应批次。加载更多时合并每页状态，不能用最后一页的结果覆盖已加载卡片。

## 4. 详情、相关推荐和分类

### GET /memes/{id}

`GET /memes/1` 返回 [detail.json](./mock/detail.json)。未点赞时 `liked_ids` 为空，点赞后返回 `[1]`，见 [liked-detail.json](./mock/liked-detail.json)。

```json
{
  "data": {"id": 1, "tag": ["经典", "大笑"], "series": "黑板前", "likes": 128, "name": "捧腹大笑的奶蛙", "width": 900, "height": 600, "created_at": "2026-01-01T00:00:00Z"},
  "liked_ids": []
}
```

### GET /memes/{id}/related

优先返回[离线计算](IMPORT.md#similar)的画面相似图片，最像的在前，最多 24 张。排除自身和已下架的图片。`total` 为仍可展示的推荐数量。排名变化导致游标失效时，请从第一页重新请求。

没有可展示的相似图片时，按同一非空系列或至少一个共同标签筛选。先放同系列，再依次按共同标签数、点赞数、ID 降序。两个 `null` 不视作同系列。

Mock 使用系列和标签。示例 `GET /memes/1/related?limit=6` 返回 [related.json](./mock/related.json)。`#24` 没有相关结果，返回空页。源 ID 不存在返回 `404`。

### GET /suggestions

访客还在打字时，猜他要搜什么。`q` 必填，是搜索框里现在的文字，1–80 字符。`GET /suggestions?q=haol` 返回：

```json
{"data": ["好累", "好冷"]}
```

- 最多 8 个，最可能的在前。没有时是空数组。
- [搜索模型](SEARCH.md)看得懂没打完的词、拼音和拼音首字母，所以“好”“hao”“haol”和“hl”都能猜到“好累”。输入法还没选好字时，也可以直接把里面的拼音发来。
- 联想来源包括在架图片名称、标签、系列及关联在架图片的模型候选。输入可忽略空格和常用标点，前缀优先，去重后返回原文。无模型时仍有三种图库来源。
- 识别为图片编号的输入、仅有分隔符的输入不联想。

### GET /tags 和 GET /series

两个接口不分页，无查询参数。按全馆包含该项的图片数量降序，同数按名称 Unicode 码点升序。`null` 不计入系列。热门标签由前端截取前 N 个，热度代表收录量。点击分类后将 `name` 传给列表的 `tag` 或 `series`。

`GET /series` 的完整响应如下。标签采用相同格式，见 [tags.json](./mock/tags.json)。

```json
{
  "data": [
    {"name": "画廊", "count": 5},
    {"name": "捧腹", "count": 4},
    {"name": "黑板前", "count": 4},
    {"name": "课堂", "count": 3}
  ]
}
```

### GET /categories

分类页一次取得 `tags` 和 `series` 两个数组。顺序、名称和数量与上面两个接口相同，每项多一个 `covers` 数组。无查询参数，不分页。完整响应见 [categories.json](./mock/categories.json)。

`covers` 是在架主图的编号，按点赞数降序，同赞数按编号降序。每个系列最多取前三张。每个标签取一张，按标签顺序优先选择前面没用过的图，最多在每个标签的前 40 张中选。没有其他选择时复用第一张。

先更新后端，再发布 Worker 和前端。匿名请求按图库版本重新验证，缓存键与 `/tags` 和 `/series` 独立。

## 5. 图片展示、下载与复制

### GET /memes/{id}/image

| 参数 | 允许值 | 默认值 |
| --- | --- | --- |
| `size` | `320`、`640`、`original` | `original` |
| `download` | `true` 或 `false` | `false` |

| 场景 | 请求 |
| --- | --- |
| 分类、搜索预览 | `GET /memes/1/image?size=320` |
| 首页信息流 | `GET /memes/1/image?size=640` |
| 详情、复制 | `GET /memes/1/image?size=original` |
| 保存原图 | `GET /memes/1/image?size=original&download=true` |

成功直接返回 `image/jpeg` 或 `image/png` 文件流，失败返回 JSON。预览按最长边等比缩小，不放大，不裁剪。未超过上限时返回原文件。`download=true` 只影响 `Content-Disposition`，因此保存原图时记得指定 `original`。文件名示例为 `naiwa-1.jpg`。

```ts
// 绑定到 img.src 和 a.href
const preview = api.image(1, 320)
const download = api.image(1, 'original', true)
```

复制需由用户点击触发。浏览器的剪贴板格式支持可能不同，可以把 JPEG 解码成 PNG 后写入剪贴板。遇到不支持、权限被拒、跨域或网络失败，保留“保存原图”和长按图片的入口。下面的转换只作用于剪贴板，下载仍使用原文件。

```ts
async function asPng(id: number): Promise<Blob> {
  const response = await fetch(api.image(id), { credentials: 'include' })
  if (!response.ok) throw new Error('读取原图失败')
  const blob = await response.blob()
  if (blob.type === 'image/png') return blob
  const bitmap = await createImageBitmap(blob)
  const canvas = document.createElement('canvas')
  canvas.width = bitmap.width
  canvas.height = bitmap.height
  canvas.getContext('2d')!.drawImage(bitmap, 0, 0)
  bitmap.close()
  return new Promise((resolve, reject) => canvas.toBlob(
    b => b ? resolve(b) : reject(new Error('无法复制图片')), 'image/png'))
}

async function copyOnClick(id: number) {
  try {
    if (!window.isSecureContext || !navigator.clipboard?.write || !window.ClipboardItem) return false
    await navigator.clipboard.write([new ClipboardItem({ 'image/png': asPng(id) })])
    return true
  } catch {
    return false // 页面展示保存入口
  }
}
```

可用 #1 测横图（900 × 600）、#2 测竖图（540 × 900）、#3 测小图（240 × 240，三档相同）、#4 测中图（480 × 360，首页返回原图）。

## 6. 账号点赞

网站注册时把自选的登录用户名同时传入 `login_name` 和初始昵称 `username`。登录及重置密码时使用 `login_name` 或 `user_id`，两者选一。修改昵称不影响登录。登录用户名已被使用时返回 409 `LOGIN_NAME_TAKEN`。

### PUT /memes/{id}/like 和 DELETE /memes/{id}/like

两者均无请求体。以 #1 为例，以下请求由同一浏览器连续发出。每次都以服务端返回的最新状态覆盖本地，不对计数重复加减。

| 操作 | 成功响应 |
| --- | --- |
| 首次 `PUT /memes/1/like` | `{"data":{"id":1,"liked":true,"likes":129}}` |
| 再次 PUT | `{"data":{"id":1,"liked":true,"likes":129}}` |
| `DELETE /memes/1/like` | `{"data":{"id":1,"liked":false,"likes":128}}` |
| 再次 DELETE | `{"data":{"id":1,"liked":false,"likes":128}}` |

请先注册或登录。所有请求使用 `credentials: 'include'`。未登录的点赞、取消及已点赞列表返回 401 AUTH_REQUIRED。旧匿名总数保留，历史记录不会自动认领。详见 [账号指南](ACCOUNTS.md)。

本地允许 `localhost` 或 `127.0.0.1` 的 HTTP 3000、5173、8000 端口跨域访问。前后端请保持同一主机名与协议，例如 `http://127.0.0.1:5173` 和 `http://127.0.0.1:8000`。避免一端用 `localhost`、另一端用 `127.0.0.1`。更简单的方式是让前端开发服务器代理 `/api` 并保留完整路径。不要直接用 `file://` 打开页面联调。

### GET /me/likes

返回当前用户点过赞的档案，按点赞时间降序，同时间按收录 ID 降序。已登录但未点赞时返回空页。取消点赞后该项从此列表消失。下例对应 [liked.json](./mock/liked.json)。

```json
{
  "data": [{"id": 1, "tag": ["经典", "大笑"], "series": "黑板前", "likes": 129, "name": "捧腹大笑的奶蛙", "width": 900, "height": 600, "created_at": "2026-01-01T00:00:00Z"}],
  "liked_ids": [1],
  "total": 1,
  "next_cursor": null
}
```

```ts
const result = await api.setLiked(1, true)
const favorites = await api.liked()
await api.setLiked(1, false)
```

同一页面共享一个客户端，切换账号时清空缓存并重置游标。示例客户端会串行发送写请求。若页面先更新按钮再请求，失败时回滚按钮和计数。详情、卡片和排行中的同一 ID 需要一起更新。

## 7. 错误处理

应用层错误的 JSON 结构固定。根据 HTTP 状态与 `error.code` 处理业务分支。中文 `message` 可用于展示，不用于判断。图片通过 `fetch` 获取时也要先看 `response.ok`。

```json
{"error": {"code": "INVALID_CURSOR", "message": "游标无效，请从第一页重新加载"}}
```

| HTTP | code | 触发示例 | 建议 |
| --- | --- | --- | --- |
| 400 | `INVALID_ARGUMENT` | 账号请求体包含无法解码的字节 | 使用 UTF-8 编码发送 JSON |
| 403 | `FORBIDDEN` | 连接或来源不允许 | 核对[运行模式、HTTPS 与 Origin](SECURITY.md#browser-security) |
| 404 | `NOT_FOUND` | `GET /memes/9999` | 展示不存在或已移除，提供返回 |
| 405 | `METHOD_NOT_ALLOWED` | `POST /memes/1/like` | 核对 HTTP 方法 |
| 413 | `INVALID_ARGUMENT` | 请求正文超过 32 KiB | 缩小请求后再提交 |
| 415 | `INVALID_ARGUMENT` | 写入的 Body 缺少正确的 Content-Type | 使用 application/json，退出和点赞可省略 Body |
| 422 | `INVALID_ARGUMENT` | `limit=51`、`size=400`、`id=0` | 修正参数，不连续重试 |
| 422 | `INVALID_CURSOR` | 游标过期或筛选条件变化 | 从第一页重取 |
| 429 | `RATE_LIMITED` | 超过[对应操作的额度](SECURITY.md#rate-limits) | 读取 `Retry-After` 秒数，暂停请求，不自动重发写入 |
| 500 | `INTERNAL_ERROR` | 服务异常 | 保留已加载内容并提供重试 |

网络中断、跨域被拒或网关返回非 JSON 时可能拿不到上述结构。示例客户端将应用错误包装为 `ApiError`，非 JSON 响应使用客户端代码 `HTTP_ERROR`，连接失败则抛出原始网络异常。

## 8. 联调检查清单

| 检查项 | 固定样例或期望 |
| --- | --- |
| 第一次进入，翻到底 | [第 1 页](./mock/page-1.json) 20 条，[第 2 页](./mock/page-2.json) 4 条，最后游标为 null |
| 首页和总榜 | [前五名](./mock/ranking.json)，同票时 #3 在 #1 前 |
| 搜索无结果 | [空列表](./mock/empty.json) 返回 200，保留筛选条件 |
| 点赞再取消 | [点赞](./mock/like.json) → [已点赞](./mock/liked.json) → [取消](./mock/unlike.json)，再次进入列表为空 |
| 图片和边界状态 | [24 张样图](./mock/images/)，#24 无标签、无系列、零赞、没有相关推荐 |
| 异常状态 | [详情不存在](./mock/not-found.json)、[参数不合法](./mock/invalid.json)、[游标失效](./mock/bad-cursor.json) |

静态错误样例仅含响应体，静态服务器读取成功通常仍返回 200。测试真实 HTTP 状态和账号隔离时请使用本地 Mock 服务。

## 合并后的旧编号

- 对旧编号访问 `GET /memes/{id}`、`/image`、`/related` 返回临时 `307`，保留 query。跟随跳转后以返回的 `data.id` 为准。避免永久缓存编号映射，管理员可撤销合并。
- 数字搜索可通过旧编号找到主图。列表、已点赞、标签和系列统计只展示在架主图。若分页锚点已合并，按现有 `INVALID_CURSOR` 规则从第一页重载。
- 登录后向旧编号发送 `PUT` 或 `DELETE /memes/{id}/like` 返回 `409`，例如 `{"error":{"code":"MEME_MERGED","target_id":12,"message":"这张奶蛙已合并，请刷新后重新确认"}}`。撤回乐观更新，刷新后让用户再次选择。不要自动重试到新 ID。TypeScript 的 `ApiError.targetId` 提供主图编号。
- 合并历史和 Undo 只在 [Local Admin](MERGES.md) 提供。
