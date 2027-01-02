# Phase 4.1D · User System 接入与验收

[开发计划](PHASE-3.2.md) · [完整清单](API-QUICKSTART.md) · [OpenAPI](openapi.json) · [TypeScript client](../frontend/naiwa.ts)

## 刷新页面后，网站怎么知道我是谁？

[![登录时服务器设置会话 Cookie。刷新后浏览器带上 Cookie 请求当前账号，服务器核对会话后返回资料或 401。](diagrams/accounts.svg)](diagrams/accounts.svg)

登录成功后，浏览器保存 `naiwa_session`，数据库只保存会话令牌的摘要。刷新时调用 `GET /api/v1/me`。如果会话已过期，接口返回 `401`，页面切回访客状态。

## 前端需要先改的三处

1. `PUT /memes/{id}/like`、`DELETE /memes/{id}/like`、`GET /me/likes` 未登录时返回 [401 AUTH_REQUIRED](mock/unauthorized.json)。点击点赞时可显示登录框，登录后重新取图再决定是否提交原操作，避免重复切换。访客看图时 liked_ids 为空。
2. 刷新后用 `GET /me` 恢复状态。401 表示 Guest。账号切换、退出或注销时丢弃旧用户的已点赞列表、liked_ids、游标和仍在途的旧响应。已点赞按点赞时间倒序，同时间按图片 ID 降序。
3. 注册后显示登录用户名，恢复码按需展开。备份含用户名、数字账号和恢复码，请访客保存在安全的地方。恢复码仅在生成时返回，不能写入日志、URL、埋点或浏览器缓存。密码和恢复码同时丢失时无法自助找回。

## API contract

Base URL 为 `/api/v1`。除头像和投稿图片上传外，写入参数以 JSON body 提交，fetch 使用 `credentials: 'include'`。所有成功状态为 200。服务设置 HttpOnly 的 `naiwa_session`（Mock 使用独立的 `naiwa_mock_session`），前端不读取 token。`/me` 仅本人可见。

登录后通过 [我的投稿](API.md#用户投稿) 上传和查看审核结果。注销时删除本人的投稿记录和待审图片，已收录图片保留并解除归属。部署时请允许 `POST /api/v1/me/submissions` 接收 5 MiB 的二进制请求体。

未公开主页的用户也能发表评论。审核通过后，账号当前的昵称和头像随评论展示，不会打开主页或喜欢列表。关闭主页后仍保留评论署名。注销会清除评论、回复和评论投票，包括本人主评论下的所有回复。详见[评论接口](API.md#图片评论与回复)。

[站内消息](API.md#消息通知)和已读状态仅收件人可访问。关闭公开主页不影响收件。审核结果仅发给投稿人或发言人。退回原因只对本人和本机管理员可见，公开主页不展示。每次读取点赞通知时检查点赞人的主页和喜欢列表是否都已公开，任一未公开时只显示「有人」，不返回点赞人的资料。注销账号时清除其收到的消息和发出的点赞通知，删除发言时清除关联消息。

| Method 和 Path | Body | 成功结果 |
|---|---|---|
| POST /auth/register | username、password，可选 login_name、avatar_id | Recovery，自动登录 |
| POST /auth/login | login_name 或 user_id，另传 password | Me，建立当前设备 Session |
| POST /auth/logout | 无 | OK，退出当前设备，可重复 |
| POST /me/logout-all | 无 | OK，撤销当前账号全部 Session，清除本机 Cookie。无有效 Session 时返回 401 |
| POST /auth/reset-password | login_name 或 user_id，另传 recovery_code、new_password | Recovery，撤销该账号所有 Session，使用新密码重新登录 |
| GET /me | 无 | Me |
| PATCH /me | username、avatar_id、bio、profile_public、likes_public，或单独提交 login_name 和 current_password | Me，修改 avatar_id 会清除自定义头像 |
| PUT /me/avatar | 图片二进制（`application/octet-stream`，不超过 5 MiB，支持 PNG/JPEG/WebP） | Me，裁剪为 256×256 PNG，设置 custom_avatar 并清空 avatar_id |
| GET /me/avatar | 无 | 当前账号的自定义头像 PNG，未设置时返回 404 |
| PUT /me/password | current_password、new_password | OK，退出所有设备。原 Recovery Code 仍有效 |
| POST /me/recovery-code | current_password | Recovery，旧码立即失效 |
| DELETE /me | current_password | OK，立即注销。先在 UI 二次确认 |
| GET /avatars | 无 | 启用中的官方头像列表和自定义头像上传开关 |
| GET /avatars/{id}/image | 无 | PNG。停用后只允许仍在使用它的账号访问 |

```ts
type Profile = { id: number; username: string; login_name: string | null; readonly display_name: string; avatar_id: number | null; custom_avatar: string | null; bio: string; profile_public: boolean; likes_public: boolean }
type Me = { data: Profile }
type Recovery = Me & { recovery_code: string }
type OK = { ok: true }
type Avatars = { data: { id: number; name: string }[]; allow_custom_avatar: boolean }
```

- 网站只要求填写登录用户名和密码。注册时将登录用户名同时传入 `login_name` 和 `username`，后者是可重复、可修改的初始昵称。两项都去除两端空格，允许 2 到 20 个汉字（包括扩展区和〇）、英文字母、数字和下划线。登录用户名还必须含汉字或英文字母。英文按小写保存和匹配。数据库保证登录用户名唯一。客户端不能设置角色。
- 公开展示用 `display_name`（昵称加 # 和用户 ID，例如小蛙#2）。修改昵称不会改变登录用户名或用户 ID。旧客户端注册时可省略 `login_name`。未设置登录用户名的用户先通过用户 ID 登录，再通过“编辑资料”输入当前密码设置一次。已有昵称不会自动变成登录用户名。
- 登录和重置密码时只传 `login_name` 或 `user_id` 其中一个。用户 ID 始终是注册响应中的正整数 `data.id`。
- 网站、本机与正式 API、Mock 对新密码使用相同规则。注册、修改和重置密码时接受 6 到 128 个字符，按 Unicode 码点计数，保留空格。登录和验证当前密码仍接受最长 128 个字符的旧密码。服务端用 Argon2id 存储密码摘要，参见 [密码存储指南](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)。
- 默认只能选择官方头像。在根目录的 `.env` 设置 `NAIWA_ALLOW_CUSTOM_AVATAR=1` 并重启 API 后，`GET /avatars` 返回 `allow_custom_avatar: true`，网站才显示上传入口。关闭后，`PUT /me/avatar` 返回 403，已保存的头像仍可读取。用户可以改用官方头像或清空头像。
- 优先展示自定义头像，其次是已启用的官方头像。两者都没有时展示默认头像。传 avatar_id 为 null 可清空头像。
- 账号注销后清除 login_name、username、avatar_id、密码与找回凭据，撤销所有 Session，删除自定义头像文件，移除该账号的点赞并回扣计数。保留不可登录的编号、创建和注销时间。不要承诺历史备份同步删除。
- 换头像或注销后，旧图立即无法通过账号接口读取。若文件被占用，服务会保留清理标记，在启动时及每分钟核对账号当前版本并重试。持续出现清理警告时，请检查存储目录权限和文件占用情况。
- `profile_public` 和 `likes_public` 均默认为 false。开启主页会公开昵称、数字编号、头像、简介、可见投稿和审核通过的评论与回复。只有同时开启喜欢列表，历史和新增点赞才会显示在[公开主页和图片详情](API.md#公开主页)。关闭主页会重置喜欢列表开关，重新开启主页需再次选择。简介为最多 80 个字符的单行文本，传空串清空。注销账号会清空简介并解除投稿关联，已收录图片仍在图库中。
- 公开接口不提供 login_name 字段。默认昵称与登录用户名相同，想分开时应先改昵称。自定义头像用公开头像接口读取，停用的官方头像在公开页使用默认头像。
- 已有匿名点赞保留总数，旧关系表只保留历史数据，旧访客 Cookie 不参与认证。新账号的已点赞始终从空列表开始。历史访客注册后可以重新以账号点赞。

### 请求示例

```ts
import { createNaiwa } from './naiwa'
const api = createNaiwa('http://127.0.0.1:8000/api/v1')
const avatars = await api.avatars()
// username、password 来自注册表单
const registration = await api.register({
  username, login_name: username, password, avatar_id: avatars.data[0]?.id ?? null,
})
// 在注册完成页展示 registration.data.login_name 和 registration.recovery_code
const me = await api.me()
// 显示 me.data.display_name，编辑框用 me.data.username
await api.setLiked(1, true)
const page = await api.liked()
await api.logout()
await api.login(username, password)
```

| HTTP | error.code | 前端操作 |
|---|---|---|
| 400 | INVALID_ARGUMENT | 检查请求体是否以 UTF-8 编码 |
| 401 | AUTH_REQUIRED | 回到访客状态，按需提示登录 |
| 401 | INVALID_CREDENTIALS | 检查登录用户名、用户 ID 或密码 |
| 401 | INVALID_RECOVERY | 核对账号和最新恢复码 |
| 409 | LOGIN_NAME_TAKEN | 请用户换一个登录用户名 |
| 403 | FORBIDDEN | 检查请求来源。上传头像时还需确认服务已开启自定义上传 |
| 404 | NOT_FOUND | 找不到头像时显示默认头像 |
| 413 | INVALID_ARGUMENT | PUT /me/avatar 图片上限为 5 MiB，其他账号请求体上限为 32 KiB |
| 415 | INVALID_ARGUMENT | PUT /me/avatar 使用 `Content-Type: application/octet-stream`，JSON 请求使用 `Content-Type: application/json` |
| 422 | WEAK_PASSWORD | 新密码命中离线 Blocklist 或只含空白，请换一个密码 |
| 422 | INVALID_AVATAR | 重新加载头像列表 |
| 422 | INVALID_ARGUMENT | 检查字段类型、长度、多余参数或凭据中不完整的字符 |
| 429 | RATE_LIMITED | 暂停请求，按 Retry-After 指定的秒数等待。见[限流规则](SECURITY.md#rate-limits) |

<a id="mock-account"></a>
## 本机 Mock 账号

在 VS Code 打开根目录的 `.env`，保留原有 PostgreSQL 设置。根据 `.env.example` 增加 `NAIWA_MOCK_USERNAME` 和 `NAIWA_MOCK_PASSWORD`。请使用独立的测试凭据，不要加 `VITE_` 前缀，不要把 `.env` 放入 frontend 或提交 Git。

- 两项都留空时不预建账号。只填一项或格式错误时启动失败，错误信息不会打印输入值。username 为 2 到 20 个汉字、英文字母、数字或下划线，测试密码为 6 到 128 个字符。建议使用随机字母和数字，避免不同工具对特殊字符的解析差异。
- 两项都设置时，Mock 启动后在临时 SQLite 中预建 User ID 1，重启还原。打开 Swagger UI，用 `POST /api/v1/auth/login` 提交数字 `user_id` 1 和本地密码。每个浏览器都需独立登录。修改配置后重启 Mock。真实 PostgreSQL 服务不会创建这个账号。
- 在 VS Code 中运行 **Naiwa: API (Mock)**，或按 [README](../README.md) 使用 Python 启动。两种方式都读取根目录 `.env`，进程环境变量优先。
- 在 `backend` 目录运行 `../.venv/bin/python -m scripts.export_contract`，在独立的临时 Mock 中自动登录并更新样例，不访问 8000。未配置时生成一次性账号，导出时用固定的展示样例替代账号信息。
- Mock 运行时另开一个 Terminal，在根目录运行 `node frontend/smoke.mjs`。修改密码和注销测试使用独立随机账号，保留预建账号。切勿将本机测试配置复制到线上。

## VS Code 本机测试

1. 在项目根目录安装依赖 `.venv/bin/python -m pip install -r backend/requirements-dev.txt`。测试假账号时使用 **Tasks: Run Task → Naiwa: API (Mock)**。先停止同端口的正式 API。Mock 在 8000 运行，重启后账号、点赞、头像恢复初始状态。建议用单独浏览器 profile。
2. 打开 [Swagger UI](http://127.0.0.1:8000/docs)。GET /avatars 选一张头像。POST /auth/register 输入 username、password 和 avatar_id。保存返回的 ID、Code。GET /me 应显示相同 ID。
3. 点赞两次同一张图片，POST /auth/logout 后 GET /me/likes 应返回 401。用另一个浏览器登录同一 ID，检查已点赞。再注册同名同头像的新用户，检查两个 ID 和列表独立。
4. 用一次 Recovery Code 重置密码，检查旧 Code 失效、旧 Session 失效，使用新密码重新登录。仅在 Mock 测试注销。也可以在项目根目录运行 `node frontend/smoke.mjs` 对 Mock 自动验收。
5. 真实开发库先做 **Naiwa: Backup Archive**，再执行 **Naiwa: Migrate Database**，确认 **Naiwa: Database Status** 显示 pg_0020。运行 **Naiwa: API (PostgreSQL)**。修改官方头像仍通过本机 8765 的 Local Admin。真实注册会分配持久 ID。

## 在 Windows 本机验证 HTTPS

本机入口只监听 `https://127.0.0.1:8443`，网站和 API 共用端口，连接真实 PostgreSQL。注册和点赞会永久保存。管理端、Swagger 和 OpenAPI 不在这个入口开放。启动命令只在当前进程中设置 HTTPS 来源和安全 Cookie，不修改根目录的 `.env`。

启动前确认数据库已迁移到 `pg_0020`。在 `%LOCALAPPDATA%\NaiwaArchive\https-8443` 准备 PEM 格式的服务器证书 `site.pem` 和对应的 ECDSA 私钥 `site.key`。证书的 IP 地址须包含 `127.0.0.1`。限制私钥的读取权限，不把它复制到仓库或网站目录。

在项目根目录的 PowerShell 运行以下命令。

```powershell
npm --prefix frontend run build
Set-Location backend
..\.venv\Scripts\python.exe -m scripts.local_https
```

按 Ctrl+C 停止服务。自签名证书不会自动加入 Windows 信任库。浏览器提示证书不受信任时，不要忽略警告或输入密码。可以另开 PowerShell 窗口，明确指定本机证书来验证只读请求。

```powershell
curl.exe --cacert "$env:LOCALAPPDATA\NaiwaArchive\https-8443\site.pem" "https://127.0.0.1:8443/api/v1/memes?limit=1"
```

每个账号最多保留 5 个有效 Session。登录时轮换本机 Cookie，超出上限时撤销最早签发的 Session。可在编辑资料页选择仅退出当前设备或退出所有设备。

## 配置及上线边界

默认只接受本机连接，允许 `localhost` 和 `127.0.0.1` 的 HTTP 3000、5173、8000 端口。自定义本机端口时，在项目根目录的 `.env` 设置 `NAIWA_ORIGINS`。多个完整来源用逗号分隔，替换默认列表。

公开部署时另行申请与正式域名匹配的受信任证书。本机证书仅供回环地址使用。上线前按以下步骤配置。

1. 备份数据库并迁移到 `pg_0020`。`users.login_name` 有唯一约束。`auth_throttles` 让连接同一数据库的进程共享限流计数。所有实例同步系统时间。
2. 把 `NAIWA_ORIGINS` 设为正式前端来源，例如 `https://gallery.example.com`，不带路径和末尾斜杠。只填 HTTPS 来源，不能混入本机 HTTP。重启服务。所有写请求都要携带列表内的单个 `Origin`，脚本也一样。
3. 在入口终止 TLS，禁止从公网直连后端。代理应覆盖客户端提供的转发头，传递真实客户端 IP 和协议。仅信任指定代理地址。核对 API 识别到 HTTPS，否则会返回 403。前后端优先同源，透传 Cookie、Set-Cookie 和请求体，禁用共享缓存。
4. 验证登录、刷新、退出及跨设备改密。会话有效期为 30 天，Cookie 使用 HttpOnly、SameSite=Lax，正式环境强制 Secure。数据库只保存令牌摘要。参见 [OWASP 会话管理指南](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html)。

注册、登录、设置登录用户名、重置密码、改密、换恢复码和注销分别按来源 IP 限速。登录和重置还分别按目标用户 ID 限速，登录用户名和用户 ID 共用该账号的额度。查不到的登录用户名或用户 ID 各自计数。每个计数窗口从首次请求开始，60 秒内允许 10 次，成功和失败都计数。超限返回 429，拒绝不会延长窗口。限流表保存键摘要、次数和过期时间，后续请求分批清理过期记录。入口还需限制总流量，避免大量请求占满数据库连接。
