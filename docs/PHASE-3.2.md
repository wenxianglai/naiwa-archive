# Phase 3.2 · User System 开发计划

基线为 Phase 3.1 的 `2e027c4`。使用独立 branch `codex/phase-3-2`，账号开发不进入综合 PR #5。公开网站的 UI 交由前端伙伴，Local Admin 保持本机独立运行。

## 目标与边界

- 账号只有一个稳定标识，即从 1 开始递增的 User ID。允许同名和共享官方头像。成功注册后展示 ID 和仅返回一次的 Recovery Code。无邮箱、手机号、公开主页、投稿或用户上传头像。
- Guest 可浏览、搜索、下载和复制。登录后可管理个人资料、密码、已点赞。网站身份不能授予 Local Admin 权限。
- 保持公开图片 URL 和 Meme 的四字段。点赞、取消点赞及已点赞列表需要登录，前端要处理 401。已有匿名点赞保留总数，不自动认领，不将不同设备的 Cookie 拼成账号。

## 同一个点赞请求发了两次，会算几次？

[![点赞接口先检查登录，再用用户编号和图片编号查询点赞记录。首次点赞加一，重复请求保持原数，未登录返回 401。](diagrams/likes.svg)](diagrams/likes.svg)

网络超时后，客户端可以重发同一个 `PUT /memes/{id}/like` 请求。同一账号对同一张图最多有一条点赞记录。要取消点赞，客户端另发 `DELETE /memes/{id}/like`。

## 交付顺序与验收

| 阶段 | 实现 | 验收 |
| --- | --- | --- |
| 3.2.1 Schema | 保留 users、avatars、memes 及旧访客表。pg_0003 新增 sessions、user_likes 和索引 | 从 pg_0002 升级后，既有图、标签、媒体路径和 likes 不变，新关系表为空 |
| 3.2.2 Authentication | 注册、登录、当前设备退出。密码用 Argon2id，随机 Session Token 放在 HttpOnly Cookie，数据库只保留摘要 | 相同 username 可注册两次。错误 ID 和错误密码提示一致。跨设备登录后退出一端不影响另一端 |
| 3.2.3 Profile | 当前账号读取、修改 username、选择或清空启用中的头像。未选择头像时由前端显示默认图 | 不能修改 ID 或 role，不能指定其他人作为请求目标，不显示公开用户列表 |
| 3.2.4 Recovery | 登录时凭当前密码改密、换发 Recovery Code 或注销。忘记密码用 User ID + Recovery Code。重置后换码并要求重新登录 | 旧 Code 不能重放，旧密码及所有旧 Session 在改密或重置后失效。注销清理身份、Session 和自己的点赞 |
| 3.2.5 Likes | 以 (user_id, meme_id) 保证唯一性。事务内更新关系和计数。列表按最近点赞优先 | 旧 Cookie 无效。新用户列表为空。重复、并发 PUT 或 DELETE 保持幂等，回收站内容不可见，恢复后重新可见 |
| 3.2.6 Frontend | 维护 API 文档、OpenAPI、TypeScript client、Mock、VS Code 指南 | Mock 和 PostgreSQL 的响应结构一致，测试注册、重启、错误、改名和账号切换，页面需在切换时清理个人缓存 |

## 实施和上线检查

1. 用随机 schema 和临时媒体目录跑测试，先验证 migration，再对本机开发库做成套备份、升级和只读核对。禁止在真实库创建测试用户。
2. 每次写请求按 Origin 校验。凭据操作有限速，账号响应禁止共享缓存。开发期使用单进程限速。多实例部署前需统一限速、配置 HTTPS 和可信代理，验证 Railway 与 Cloudflare 的 Cookie 转发。
3. 前后端协调切换。旧客户端可继续看图，未适配登录时无法点赞。测试时用独立浏览器 profile，避免混用 Mock 与本地真实账号。
4. 回退前停止写入并备份。迁移只加表，禁止对有账号数据的库直接执行破坏性 downgrade。回退到旧 snapshot 会丢失快照后的变更。
