# Phase 4.1D · User System 接入与验收

[开发计划](PHASE-3.2.md) · [完整清单](API-QUICKSTART.md) · [OpenAPI](openapi.json) · [TypeScript client](../frontend/naiwa.ts)

## 刷新页面后，网站怎么知道我是谁？

[![登录时服务器设置会话 Cookie。刷新后浏览器带上 Cookie 请求当前账号，服务器核对会话后返回资料或 401。](diagrams/accounts.svg)](diagrams/accounts.svg)

登录成功后，浏览器保存 `naiwa_session`，数据库只保存会话令牌的摘要。刷新时调用 `GET /api/v1/me`。如果会话已过期，接口返回 `401`，页面切回访客状态。

## 前端需要先改的三处

1. `PUT /memes/{id}/like`、`DELETE /memes/{id}/like`、`GET /me/likes` 未登录时返回 [401 AUTH_REQUIRED](mock/unauthorized.json)。点击点赞时可显示登录框，登录后重新取图再决定是否提交原操作，避免重复切换。访客看图时 liked_ids 为空。
2. 刷新后用 `GET /me` 恢复状态。401 表示 Guest。账号切换、退出或注销时丢弃旧用户的已点赞列表、liked_ids、游标和仍在途的旧响应。已点赞按点赞时间倒序，同时间按图片 ID 降序。
3. 注册成功时突出显示 **User ID** 和 **Recovery Code**，提供用户主动复制或保存的按钮，离开前提醒保存。username 和 avatar 可重复，不能用来找回身份。Code 仅在生成的那次响应中出现。不要写进日志、URL、埋点或浏览器持久化缓存。丢失密码和 Code 时没有自助找回方式。

## API contract

Base URL 为 `/api/v1`。所有写入参数以 JSON body 提交，fetch 使用 `credentials: 'include'`。所有成功状态为 200。服务设置 HttpOnly 的 `naiwa_session`（Mock 使用独立的 `naiwa_mock_session`），前端不读取 token。个人资料仅当前账号可见。

| Method 和 Path | Body | 成功结果 |
|---|---|---|
| POST /auth/register | username、password、可选 avatar_id | Recovery，自动登录 |
| POST /auth/login | user_id、password | Me，建立当前设备 Session |
| POST /auth/logout | 无 | OK，退出当前设备，可重复 |
| POST /me/logout-all | 无 | OK，撤销当前账号全部 Session，清除本机 Cookie。无有效 Session 时返回 401 |
| POST /auth/reset-password | user_id、recovery_code、new_password | Recovery，撤销该账号所有 Session，使用新密码重新登录 |
| GET /me | 无 | Me |
| PATCH /me | username 和 avatar_id 至少一项 | Me，省略的字段不变 |
| PUT /me/password | current_password、new_password | OK，退出所有设备。原 Recovery Code 仍有效 |
| POST /me/recovery-code | current_password | Recovery，旧码立即失效 |
| DELETE /me | current_password | OK，立即注销。先在 UI 二次确认 |
| GET /avatars | 无 | 公开的启用中头像列表 |
| GET /avatars/{id}/image | 无 | PNG。停用后只允许仍在使用它的账号访问 |

```ts
type Profile = { id: number; username: string; readonly display_name: string; avatar_id: number | null }
type Me = { data: Profile }
type Recovery = Me & { recovery_code: string }
type OK = { ok: true }
type Avatars = { data: { id: number; name: string }[] }
```

- user_id 为正整数，注册后用响应的 data.id 登录。同名、同头像不代表同一个人。username 去除两端空格后为 2–20 个字符，按 Unicode 码点计数。允许统一汉字（包括扩展区）、〇、英文字母、数字 0–9 和下划线，例如「二〇二六」「𠮷野」。用户角色不能由客户端设置。
- 用户名展示用只读的 `data.display_name`，例如 `小蛙#2`。注册或编辑只提交原始 `username`，例如 `小蛙`。改名后后缀保持不变。登录仍输入数字 ID。
- 注册、修改和重置时新密码为 6–128 个字符，包含两端，保留空格和中文。登录和验证当前密码仍接受最长 128 个字符的旧密码，前端不要截断。当前实现通过 Argon2id 储存密码，参见 [OWASP Authentication](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html) 和 [Password Storage](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)。
- 每个账号在成功登录时保留最近签发的 5 个有效 Session，包括本次。同一浏览器再次登录会先撤销原先的 Cookie 对应的 Session。不同浏览器或独立浏览器配置分别计数。同一浏览器中共享 Cookie 的标签页共用一个 Session。
- 退出当前设备用 `api.logout()`，退出所有设备用 `api.logoutAll()`。后者无需传入用户 ID。旧设备下次访问私有数据时会收到 `401 AUTH_REQUIRED`。用户可在「编辑资料 → 退出登录」中选择。
- 注册、改密、重置时仅针对完整新密码检查本地常见弱密码列表，也拒绝纯空白。失败不会改动已有密码、Recovery Code 或 Session。重置成功后若浏览器登录的是其他账号，会保留该账号的登录状态。
- avatar_id 为空时由前端展示默认头像。传 null 清空。只可选官方提供且启用的头像。若清单为空仍可注册。
- 账号注销后清除 username、avatar_id、密码与找回凭据，撤销所有 Session，移除该账号的点赞并回扣计数。保留不可登录的编号、创建和注销时间。不要承诺历史备份同步删除。
- 已有匿名点赞保留总数，旧关系表只保留历史数据，旧访客 Cookie 不参与认证。新账号的已点赞始终从空列表开始。历史访客注册后可以重新以账号点赞。

### 请求示例

```ts
import { createNaiwa } from './naiwa'
const api = createNaiwa('http://127.0.0.1:8000/api/v1')
const avatars = await api.avatars()
// username、password 来自注册表单
const registration = await api.register({
  username, password, avatar_id: avatars.data[0]?.id ?? null,
})
// 在注册完成页展示 registration.data.id 和 registration.recovery_code
const me = await api.me()
// 显示 me.data.display_name，编辑框用 me.data.username
await api.setLiked(1, true)
const page = await api.liked()
await api.logout()
await api.login(me.data.id, password)
```

| HTTP | error.code | 前端操作 |
|---|---|---|
| 400 | INVALID_ARGUMENT | 检查请求体是否以 UTF-8 编码 |
| 401 | AUTH_REQUIRED | 回到访客状态，按需提示登录 |
| 401 | INVALID_CREDENTIALS | 检查登录 ID / 密码或当前密码 |
| 401 | INVALID_RECOVERY | 核对 ID 和最新 Recovery Code |
| 403 | FORBIDDEN | 检查 HTTPS、Origin 及本机访问限制 |
| 404 | NOT_FOUND | 找不到头像时显示默认头像 |
| 413 | INVALID_ARGUMENT | 请求体超过 32 KiB，缩小请求后再提交 |
| 415 | INVALID_ARGUMENT | 非空 Body 使用 application/json，勿重复发送 Content-Type |
| 422 | WEAK_PASSWORD | 提示更换常见密码或纯空白密码，保留当前表单 |
| 422 | INVALID_AVATAR | 重新加载头像列表 |
| 422 | INVALID_ARGUMENT | 检查字段类型、长度、多余参数或凭据中不完整的字符 |
| 429 | RATE_LIMITED | 暂停请求，按 Retry-After 指定的秒数等待。见[限流规则](SECURITY.md#rate-limits) |

<a id="mock-account"></a>
## 本机 Mock 账号

在 VS Code 打开根目录的 `.env`，保留原有 PostgreSQL 设置。根据 `.env.example` 增加 `NAIWA_MOCK_USERNAME` 和 `NAIWA_MOCK_PASSWORD`。请使用独立的测试凭据，不要加 `VITE_` 前缀，不要把 `.env` 放入 frontend 或提交 Git。

- 两项都留空时不预建账号。只填一项或格式错误时启动失败，错误信息不会打印输入值。username 为 2–20 个汉字、英文字母、数字或下划线，密码为 6–128 个字符。建议使用随机字母和数字，避免不同工具对特殊字符的解析差异。
- 两项都设置时，Mock 启动后在临时 SQLite 中预建 User ID 1，重启还原。打开 Swagger UI，用 `POST /api/v1/auth/login` 提交数字 `user_id` 1 和本地密码。每个浏览器都需独立登录。修改配置后重启 Mock。真实 PostgreSQL 服务不会创建这个账号。
- 在 VS Code 中运行 **Naiwa: API (Mock)**，或按 [README](../README.md) 使用 Python 启动。两种方式都读取根目录 `.env`，进程环境变量优先。
- 在 `backend` 目录运行 `../.venv/bin/python -m scripts.export_contract`，在独立的临时 Mock 中自动登录并更新样例，不访问 8000。未配置时生成一次性账号，导出时用固定的展示样例替代账号信息。
- Mock 运行时另开一个 Terminal，在根目录运行 `node frontend/smoke.mjs`。修改密码和注销测试使用独立随机账号，保留预建账号。切勿将本机测试配置复制到线上。

## VS Code 本机测试

1. 在项目根目录安装依赖 `.venv/bin/python -m pip install -r backend/requirements-dev.txt`。测试假账号时使用 **Tasks: Run Task → Naiwa: API (Mock)**。先停止同端口的正式 API。Mock 在 8000 运行，重启后账号、点赞、头像恢复初始状态。建议用单独浏览器 profile。
2. 打开 [Swagger UI](http://127.0.0.1:8000/docs)。GET /avatars 选一张头像。POST /auth/register 输入 username、password 和 avatar_id。保存返回的 ID、Code。GET /me 应显示相同 ID。
3. 点赞两次同一张图片，POST /auth/logout 后 GET /me/likes 应返回 401。用另一个浏览器登录同一 ID，检查已点赞。再注册同名同头像的新用户，检查两个 ID 和列表独立。
4. 用一次 Recovery Code 重置密码，检查旧 Code 失效、旧 Session 失效，使用新密码重新登录。仅在 Mock 测试注销。也可以在项目根目录运行 `node frontend/smoke.mjs` 对 Mock 自动验收。
5. 真实开发库先做 **Naiwa: Backup Archive**，再执行 **Naiwa: Migrate Database**，确认 **Naiwa: Database Status** 显示 pg_0009。运行 **Naiwa: API (PostgreSQL)**。修改官方头像仍通过本机 8765 的 Local Admin。真实注册会分配持久 ID。

## 配置及上线边界

默认放行 localhost 和 127.0.0.1 的 HTTP 3000、5173、8000 端口。自定义前端使用项目根目录 .env 的 NAIWA_ORIGINS，逗号分隔完整 Origin，替换默认列表。写请求检查 Origin。前后端统一主机名或同源代理。Session 有效期为 30 天，数据库只保留随机令牌摘要。请求是 HTTPS 或配置的 Origin 全部使用 HTTPS 时自动启用 Secure，部署时显式设置 NAIWA_SECURE_COOKIE=1。参见 [OWASP Session Management](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html)。

不同实例共用 [PostgreSQL 限流](SECURITY.md#rate-limits)。全 HTTPS 模式要求每次写入携带一个允许的 Origin，关闭在线 Swagger UI。上线前需验证[代理、Cookie 和浏览器策略](SECURITY.md#browser-security)，并审查备份保留期。Cloudflare 必须透传 Cookie、Set-Cookie 和请求体，不共享缓存账号或点赞状态。旧的匿名写入服务需要同时停用。尚未进行线上部署。
