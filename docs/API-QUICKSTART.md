# 奶蛙档案馆 · Frontend API 清单

**Phase 4.1D · v1.3.0**　[完整说明与示例](API.md) · [OpenAPI 3.1](openapi.json) · [TypeScript client](../frontend/naiwa.ts) · [Mock JSON](mock/all.json)

## 本地联调选哪个后端？

[![网站使用同一套接口。Mock 读取临时样例，真实图库从 PostgreSQL 查询记录并从本机目录读取图片。](diagrams/quickstart.svg)](diagrams/quickstart.svg)

要复现下文的请求结果，选择 Mock。要验证自己导入的图片或重启后保留的点赞，选择真实图库。切换时，客户端仍然请求 `/api/v1`。

## 调用前的准备

每个账号最多 5 个有效 Session。新密码命中离线 Blocklist 或仅含空白时返回 422 WEAK_PASSWORD。线上写入须使用允许的 HTTPS Origin，详见 [Browser Security](SECURITY.md#browser-security)。

登录用唯一的登录用户名 `login_name` 或用户 ID `id`。登录用户名设置后不能修改。昵称 `username` 可以重复、可以修改，展示用 `display_name`（如 `小蛙#2`）。注册、改密、重置的新密码为 6 到 128 个字符。登录和验证当前密码时仍接受最长 128 个字符的旧密码。

从项目根目录按 [README](../README.md) 安装依赖。只做前端联调时，用 VS Code → Tasks: Run Task → **Naiwa: API (Mock)**，无需安装 PostgreSQL。24 条样例重启还原。真实数据使用 **Naiwa: API (PostgreSQL)**，两个 task 共用 8000，同时只开一个。8765 仅供本机管理，不供前端调用。

- 本地 Base URL 为 `http://127.0.0.1:8000/api/v1`，同源代理用 `/api/v1`。本机 [Swagger UI](http://127.0.0.1:8000/docs) 可试请求。线上地址待部署。
- 共 36 个操作。成功返回 200。图片以外均为 JSON。所有 fetch 加 `credentials: 'include'`。开发时两端统一用 127.0.0.1，或统一用 localhost。
- 页面统一写「已点赞」。使用账号 Session。点赞、取消、已点赞列表、投稿和发表回复等操作未登录返回 401 AUTH_REQUIRED。
- 账号操作、点赞、搜索、搜索提示和原图下载可能返回 `429 RATE_LIMITED`。用 `ApiError.retryAfter` 读取等待秒数。不要自动重发写入。详见[额度表](SECURITY.md#rate-limits)。

| Method | Path | 参数 | 用途与返回 |
|---|---|---|---|
| GET | `/memes` | q, ask, mode, tag, tag_mode, exclude_tag, series, min_likes, max_likes, added_after, added_before, sort, limit, cursor | 首页、搜索、筛选、排行 · Page |
| GET | `/memes/{id}` | — | 详情 · Detail |
| GET | `/memes/{id}/image` | size, download | 预览、复制、保存 · JPEG 或 PNG |
| GET | `/memes/{id}/related` | limit, cursor | 相关奶蛙 · Page |
| GET | `/memes/{id}/people` | — | 公开投稿人和最近公开点赞用户 |
| GET | `/users/{id}` | tab, include_comments, limit, cursor | 公开主页，tab 可选 feed、post、like，动态传 include_comments=true 获取已通过的发言 |
| GET | `/memes/{id}/comments` | order, offset, focus | 评论与回复，传 focus 定位到发言所在的主评论 |
| POST | `/memes/{id}/comments` | text, reply_to_id | 提交评论或回复，等待审核 |
| GET | `/comments/{id}/avatar` | — | 可见发言的自定义头像 |
| PUT | `/comments/{id}/vote` | choice | 赞、踩或取消投票 |
| DELETE | `/comments/{id}` | — | 删除自己的发言 |
| GET | `/me/submissions` | before, focus | 本人投稿和审核结果，传 focus 定位到指定投稿 |
| GET | `/me/notifications` | before, limit, category, unread_only | category 传 all、likes、comments 或 reviews，unread_only=true 只看未读，limit=0 只查该分类未读数 |
| POST | `/me/notifications/read` | id 或 through、category | 标记单条或当前分类截至指定编号的消息为已读 |
| POST | `/me/submissions` | 图片二进制 | 提交图片，等待审核 |
| GET | `/users/{id}/avatar` | — | 公开自定义头像 PNG |
| GET | `/suggestions` | `q` | 边打字边猜的搜索词，最多 8 个 · Suggestions |
| GET | `/tags` | — | 全部标签，按图片数降序 · Facets |
| GET | `/series` | — | 全部系列，按图片数降序 · Facets |
| GET | `/me/likes` | limit, cursor | 已点赞，按点赞时间降序，同时间按图片 ID 降序 · Page |
| PUT | `/memes/{id}/like` | — | 点赞 · LikeResult |
| DELETE | `/memes/{id}/like` | — | 取消点赞 · LikeResult |

**搜索联调**　打字时可用 `GET /memes?mode=text&q=经典%20大笑&sort=relevance`，提交时可改用 `mode=hybrid`。请保留用户输入的空格和标点。新版搜索由 Backend 处理紧凑匹配和多词 AND。可对比 `GET /memes?mode=text&q=经典大笑&sort=relevance`，连续输入时优先完整匹配，未命中才尝试用在架 Tag 和 Series 拆词。未配置模型也能查文字，`GET /suggestions` 可以联想在架图片名称、标签和系列，返回原文。已有请求和 Page 返回结构保持兼容。TypeScript 客户端的 `Search` 类型已支持新参数。见 [Search Core](SEARCH.md#search-core)。

**账号和头像** · [完整字段、错误与验收步骤](ACCOUNTS.md)。所有路径沿用上面的 Base URL。

| Method | Path | JSON body | 用途 |
|---|---|---|---|
| POST | `/auth/register` | username、password，可选 login_name、avatar_id | 注册、自动登录，保存登录用户名与恢复码 |
| POST | `/auth/login` | login_name 或 user_id，另传 password | 登录 |
| POST | `/auth/logout` | — | 当前设备退出 |
| POST | `/me/logout-all` | — | 退出当前账号的所有设备，含本机。需要登录 |
| POST | `/auth/reset-password` | login_name 或 user_id，另传 recovery_code, new_password | 重置、换码、退出全部设备 |
| GET | `/me` | — | 当前用户 |
| PATCH | `/me` | username、avatar_id、bio、profile_public、likes_public，或单独传 login_name 和 current_password | 更新资料或首次设置登录用户名 |
| PUT | `/me/avatar` | 图片二进制 | 上传自定义头像，未开启时返回 403 |
| GET | `/me/avatar` | — | 本人自定义头像 PNG |
| PUT | `/me/password` | current_password, new_password | 改密并退出全部设备 |
| POST | `/me/recovery-code` | current_password | 换发恢复码 |
| DELETE | `/me` | current_password | 注销账号 |
| GET | `/avatars` | — | 官方头像列表和上传开关 `allow_custom_avatar` |
| GET | `/avatars/{id}/image` | — | 头像 PNG |

```ts
type Meme = { id: number; tag: string[]; series: string | null; likes: number }
type MemeResponse = Meme & { name: string | null; width: number; height: number; created_at: string }
type Page = { data: MemeResponse[]; liked_ids: number[]; total: number; next_cursor: string | null }
type Detail = { data: MemeResponse; liked_ids: number[] }
type Facets = { data: { name: string; count: number }[] }
type LikeResult = { data: { id: number; liked: boolean; likes: number } }
```

列表、排行、详情、相关图片和已点赞中的每张图都返回全部八个字段。未命名时 `name` 固定为 null，显示编号。用 `width / height` 预留空间。`created_at` 为 UTC 收录时间，显示时可转为本地时间。TypeScript client 的 `Meme` 保留旧缓存结构。请在前端整理图片、刷新缓存及切换点赞状态时保留新字段。

1. 首页默认 `sort=newest`，另有 `oldest` 和 `likes`。总榜用 `/memes?sort=likes&limit=10`，同票按 ID 降序。热门标签取 /tags 前 N 项。
2. q 纯数字精确查 ID，其余查名称、标签和系列子串。标签与系列精确匹配，重复 tag 取交集，例如 `/memes?tag=经典&tag=艺术&series=画廊`。空条件省略。
3. limit 为 1–50，默认 20。下一页原样传回 next_cursor 作为 cursor，null 代表结束。切换条件时从第一页开始。
4. size 可选 320（搜索）、640（首页）、original（默认，详情及复制）。不放大小图。保存用 `?size=original&download=true`。复制由前端处理。
5. 用 liked_ids 判断当前页的点赞状态，用写请求返回的 likes、liked 更新对应 ID。写请求串行发送，重复操作不累加。请勿共享缓存个性化响应。
6. 失败读取 `error.code` 和 `error.message`。404 NOT_FOUND、405 METHOD_NOT_ALLOWED、422 INVALID_ARGUMENT / INVALID_CURSOR、500 INTERNAL_ERROR。游标失效则刷新第一页。
