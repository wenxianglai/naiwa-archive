# Phase 4.1A–D · 公开 API、PostgreSQL 权限和账号安全

## 日常开发

在 VS Code 打开项目根目录。本机账号和端口不变。当前分支使用 `pg_0019`，真实图库须先[备份并升级](POSTGRES.md#phase-41c-升级)，再启动 `bun run dev:all`。隔离测试无需启动日常开发服务。

在 VS Code 的 **Terminal → New Terminal** 中运行以下命令即可检查本机的 Python 和 Frontend 规则。示例使用 macOS。

```sh
(cd backend && NAIWA_TEST_POSTGRES=0 ../.venv/bin/python -m pytest -q tests/test_input_limits.py tests/test_accounts.py tests/test_contract.py tests/test_rate_limits.py tests/test_browser_security.py)
(cd frontend && node --test tests/account.test.mjs)
```

## API Contract

- 注册、改密和重置的新密码允许 6–128 个 Unicode 码点，保留空格，前后端均不截断。当前密码验证仍允许原有的 1–128 个字符。6 位是本项目的兼容下限，建议使用密码管理器生成单独的长密码。单因素登录的建议可参考 [OWASP Authentication](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html)。
- 公开 `/api/v1/` JSON 写操作的 Body 最多 32 KiB，包含 JSON 编码开销。按实际接收字节数校验，包括没有 Content-Length 的分块请求。现有账号请求只接受一个扁平对象，拒绝重复字段、嵌套值和额外字段。退出及点赞操作无需 Body。无效 UTF-8 Body 返回 400，超出大小返回 413，其余输入校验失败通常为 422。沿用 `INVALID_ARGUMENT` 和现有错误结构。
- 查询字符串按 URL 编码后限 16 KiB，保留多次 `tag` 和 `exclude_tag`。搜索长度 80、标签和合集 40、每组筛选最多 10 项、每页最多 50 张、Cursor 最长 256。Tag、Series 和图片名称的共享校验也用于 Local Admin 和导入。单引号、百分号、下划线及中文标点可以作为普通文本输入。
- Local Admin 的文件上传、批量审核和导入不经过公开 API 的 JSON 限制。自定义头像默认关闭。显式开启后仅 PUT /me/avatar 接受 application/octet-stream，最大 5 MiB。
- 数据库异常对外统一返回 `500 INTERNAL_ERROR`。诊断时只在可信的本机环境查看错误，避免保存密码、恢复码、Cookie 或带参数的 SQL。

## Phase 4.1B · Authentication 与 Session

- 新密码的离线 Blocklist 在 Backend 执行，比较时对完整密码做大小写折叠，拒绝命中值和纯空白。保存和验证仍用原始输入及 Argon2id。现有账号可以使用原密码登录或验证身份。Blocklist 只覆盖少量高频值，不查询外部泄露数据库。参见 [NIST SP 800-63B](https://pages.nist.gov/800-63-4/sp800-63b.html#passwordver)。
- Session 有效期固定 30 天，数据库只保存随机 Token 的摘要。Cookie 使用 HttpOnly、SameSite=Lax 和 Path=/api/v1。HTTPS 请求或全 HTTPS 的 Origin 配置自动设置 Secure。生产环境显式设置 `NAIWA_SECURE_COOKIE=1`，并在代理和应用之间正确传递 HTTPS 信息。
- 注册或登录时在同一事务中撤销浏览器旧 Session、清理过期记录，并为新 Session 留出名额。并发登录通过账号行锁串行处理。按签发先后保留最多 5 个有效 Session。已有超过 5 个的账号下次成功登录时收敛到上限，无需批量清理。
- 「退出所有设备」仅根据当前有效 Cookie 确认账号。改密、找回密码、注销账号也会撤销该账号全部 Session。找回密码需要最新 Recovery Code，成功后换发新码。主动换码需验证当前密码。普通改密保留原码。
- 用两个独立浏览器登录同一临时账号，在一个浏览器里依次选择「编辑资料 → 退出登录 → 退出所有设备」。两边刷新后都应回到访客状态。重新登录后选择「仅退出当前设备」，另一个已登录的浏览器应保持在线。完整调用见 [账号文档](ACCOUNTS.md)。

<a id="rate-limits"></a>
## Phase 4.1C · Rate Limiting 与 Anti-Abuse

每组额度从首次计数开始，窗口固定 60 秒。下列数字是开发期默认值，尚未按公网流量校准。每组分别计数，两个维度都有限制时，任一维度达到上限即拒绝后续请求。规则定义见 [rate_limits.py](../backend/app/services/rate_limits.py)。

| 操作 | 每个来源 IP | 每个账号 |
| --- | ---: | ---: |
| 注册 | 10 | — |
| 登录、凭恢复码重置密码、设置登录用户名、上传头像，各自独立 | 10 | 10 |
| 改密、换恢复码、注销账号，各自独立 | 10 | 10 |
| 编辑资料 | 120 | 30 |
| 点赞与取消点赞，共用额度，跨图片 | 240 | 60 |
| 带 q 或 ask 的搜索，含翻页 | 60 | — |
| 有效搜索提示 | 120 | — |
| 原图或显式下载，共用额度，跨图片 | 120 | — |

- 公开 API 通过参数和来源校验后才进入计数。登录和重置将登录用户名和数字 ID 映射到同一账号额度，未知用户名单独计数，其他涉及账号的操作由有效 Session 确定账号。所有设备共享账号额度。退出本机和退出所有设备单独可用。无关键词浏览、普通 320 / 640 预览和本机 Admin 操作不占表中额度。
- 计数独立于业务事务，登录失败、凭据无效和业务回滚都不会撤销已计入的请求。先检查来源，再检查账号。来源已达上限时不创建新的账号计数。被拒绝的维度不会延长窗口。收到 `429 RATE_LIMITED` 时按 `Retry-After` 给出的整数秒等待，过期后可重试。不要循环重发。可参考 [RFC 6585 §4](https://www.rfc-editor.org/rfc/rfc6585#section-4) 和 [OWASP Authentication](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html#login-throttling)。
- 默认使用 SQL。同一 PostgreSQL 数据库中的 API 实例用 [ON CONFLICT](https://www.postgresql.org/docs/current/sql-insert.html) 原子计数。各实例应保持系统时间同步。Mock 在自己的临时 SQLite 库内执行相同规则。限流表只保存操作和来源或账号组合的摘要、计数和到期时间。摘要仍可关联，按敏感数据保护。每次放行最多清理 100 条过期记录，空闲期保留至后续请求。计数失败时沿用脱敏数据库错误，不回退到单进程限流。
- 取 ASGI 的 `request.client.host`，应用不直接解析客户端传入的 Forwarded 或 X-Forwarded-For。部署在反向代理后需按实际拓扑设置可信代理，并确认不同客户端能被区分。校园网等共享出口的用户共用 IP 额度。公网部署前还要在入口限制异常请求和流量。
- 采用独立数据库角色时，升级后以建表账号重新应用 [02_runtime_grants.sql](../backend/sql/02_runtime_grants.sql)。公开角色对限流表仅需 SELECT、INSERT、DELETE 和两个计数相关列的 UPDATE 权限。默认无需 Redis 服务。

### 可选的 Redis 限流

在公开 API 上设置 `NAIWA_REDIS_URL` 后，来源和账号计数都写入 Redis。账号、会话和投票记录仍保存在 SQL。所有副本必须使用相同的 Redis 数据库和 `NAIWA_REDIS_KEY_PREFIX`（默认 `naiwa:throttle:v1`），不同环境应使用独立前缀。生产环境使用私有网络、访问凭据和 `rediss://` 加密连接，避免把连接串写入日志。

每个键由前缀和摘要组成。Lua 脚本原子更新单个计数，首次计数时设置 60 秒过期时间。建议使用独立实例和 `noeviction` 策略，避免提前驱逐计数。Redis 不可用时，受限请求返回 503，不会切回 SQL。切换存储或更换前缀时不会复制已有计数。上线或回滚时，先暂停受限流量 60 秒，再统一切换全部副本。回滚时移除 `NAIWA_REDIS_URL`，保留原有限流表及其权限。

在独立的测试 Redis 上验证时，进入 `backend`，运行 `NAIWA_TEST_REDIS_URL=redis://127.0.0.1:6379/1 python -m pytest -q`。

<a id="browser-security"></a>
## Phase 4.1D · API & Browser Security

`NAIWA_ORIGINS` 同时决定允许的网站和运行模式。默认配置适合 VS Code Tasks 和 `bun run dev:all`。本地开发不需要改 .env。若需覆盖默认值，填写浏览器实际发送的完整 Origin。多个值用英文逗号分隔，域名小写，省略默认端口和结尾斜杠。不能使用通配符、null、路径、空项或混合 HTTP 与 HTTPS。

| 行为 | 本机 HTTP | 全 HTTPS |
| --- | --- | --- |
| 配置示例 | `http://127.0.0.1:5173,http://127.0.0.1:8000` | `https://archive.example` |
| 连接 | Host 和连接来源都须为 loopback | ASGI scheme 须为 https，HTTP 直接返回 403，含预检 |
| POST、PATCH、PUT、DELETE | 校验 Origin。缺失时仅允许 Sec-Fetch-Site 为空缺或单个 same-origin 的请求 | 必须携带一个完全匹配的 Origin，包括退出和点赞 |
| Swagger UI 和 OpenAPI | 保留 /docs 与 /openapi.json | /docs、/docs/oauth2-redirect 和 /openapi.json 均返回 404 |
| Session Cookie | HTTP 默认不设 Secure，可用 NAIWA_SECURE_COOKIE=1 强制启用 | 始终设置 Secure |
| HSTS | 不发送 | max-age 为一年，仅限当前主机 |

- 默认 Origin 包括 localhost 和 127.0.0.1 的 HTTP 3000、5173、8000 端口。使用 Swagger UI 写入时，8000 的 Origin 也要在列表内。开发入口关闭了 Uvicorn 的 proxy headers。Local Admin 在 8765 独立运行，沿用自身校验。
- Browser 会自动发送 Origin。Frontend 沿用 `credentials: 'include'` 和现有 TypeScript client。除自定义头像外，账号和点赞的非空 Body 使用 `application/json`，支持 charset 参数。无 Body 的退出和点赞可省略 Content-Type。格式不支持时返回 415。客户端可以读取 Retry-After 和 Content-Disposition。CORS 限制浏览器读取响应，服务器在执行写操作前另行校验 Origin。账号权限仍由 Session 判断。参见 [FastAPI CORS](https://fastapi.tiangolo.com/tutorial/cors/) 和 [OWASP CSRF 防护](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html)。
- 优先通过同一网站代理 API。代理应保留浏览器原始 Origin、Cookie 和 Set-Cookie，按外部实际路径设置 ASGI root_path。例如外部前缀为 `/archive` 时，登录与退出都使用 `Path=/archive/api/v1`。保持 HttpOnly、SameSite=Lax。Origin 放行不会使浏览器自动携带跨站 Cookie。
- 上线前确认 TLS 终止点、到应用的可信网络路径、scheme 和客户端 IP。由入口覆盖来自客户端的转发头，在 Uvicorn 只信任实际代理，不使用全局通配。不能确认 HTTPS 时应停止上线。参见 [Uvicorn 设置](https://uvicorn.dev/settings/#http)。
- API 返回 private, no-store、nosniff、禁止嵌入、no-referrer 和 Permissions-Policy。JSON、图片和错误响应使用严格 CSP。本机 Swagger UI 保留脚本加载能力。Cloudflare Worker 对自行生成的错误和图片也设置相同的浏览器防护。参见 [OWASP HTTP Headers](https://cheatsheetseries.owasp.org/cheatsheets/HTTP_Headers_Cheat_Sheet.html)。

前端生产构建在 `frontend/dist/_headers` 中生成适用于所有静态路径的规则。页面禁止被嵌入，脚本只允许本站和 Cloudflare Turnstile，样式和字体允许 Google Fonts。页面布局仍需要内联样式。导览视频读取失败时会下载整段再播放，因此 `media-src` 允许本站和 `blob:`。首页在 `head` 中同步加载 `frontend/public/preload.js`，以便在首次布局前判断是否恢复滚动位置。该文件直接复制到产物，需兼容 Safari 12。其他托管平台如果不读取 `_headers`，请在网关配置等效响应头。

发布后在浏览器网络面板核对首页和直接打开的 `/explore` 均有 Content-Security-Policy、X-Frame-Options 和 Strict-Transport-Security。确认字体、缩略图和登录验证正常，控制台没有策略拦截提示。Vite 本机预览不会自动应用 Cloudflare 规则。

在 VS Code Terminal 里从项目根目录运行下列隔离测试，使用临时图片和账号。HTTPS、非本机来源和代理前缀由 ASGI 模拟。上线前仍需经真实网关检查 HTTPS、登录、刷新、点赞、退出和 Cookie 清除。

```sh
(cd backend && NAIWA_TEST_POSTGRES=0 ../.venv/bin/python -m pytest -q tests/test_browser_security.py tests/test_contract.py)
```

## 数据访问和事务

用户输入作为 SQLAlchemy 绑定值，排序只使用约定枚举对应的列。不要将请求中的列名、方向或文本拼进 SQL。搜索和标签的回归测试会检查数据库收到的语句与实际匹配结果。参见 [OWASP SQL Injection Prevention](https://cheatsheetseries.owasp.org/cheatsheets/SQL_Injection_Prevention_Cheat_Sheet.html)。

公开 API 的 PostgreSQL 查询事务采用 REPEATABLE READ 和 READ ONLY。写事务沿用现有锁和唯一约束。两种事务都设置单条语句 5 秒、单次等锁 2 秒的初始上限。SET LOCAL 在事务结束后失效，不影响后续连接的管理操作、备份或 Migration。它们不限制完整 HTTP 请求或外部模型耗时。部署前需用实际数据测试慢查询和并发写入。参见 [PostgreSQL Timeout 配置](https://www.postgresql.org/docs/current/runtime-config-client.html)。

## 可选的独立部署配置

下列脚本为全新专用 PostgreSQL 环境提供 `pg_0019` 权限模板。它们不在应用启动或 Migration 中自动执行。角色名在整个 PostgreSQL 实例内共享。已有同名角色或已由其他账号建表的数据库需先核对对象所有权，避免混用。云服务提供的授权范围在部署阶段单独确认。

1. 在全新的专用测试库，用有建角色及 Schema 授权权限的维护账号执行 [01_roles.sql](../backend/sql/01_roles.sql)。脚本创建两个无预设密码的登录角色，并收回 PUBLIC 在 public Schema 上的建表权限。用受保护的方式分别设置密码，不提交到仓库。若数据库默认禁止 CONNECT，由数据库管理员单独授予这两个角色连接此库的权限。
2. 在独立的 Migration 环境为 `NAIWA_DB_USER` 和 `NAIWA_DB_PASSWORD` 设置 `naiwa_migration` 及其凭据，运行 `bun run db:migrate`。再以建表账号执行 [02_runtime_grants.sql](../backend/sql/02_runtime_grants.sql)。后续 Schema 变化要单独复查权限。
3. 公开 API 进程只接收 `naiwa_runtime` 的连接凭据，设置 `NAIWA_REQUIRE_RUNTIME_ROLE=1`。启动检查会核对当前角色、成员关系、关键授权和禁止项。它只做检查，不修改权限，也不能替代对所有对象的权限审阅。不要给公开进程提供 Migration 或 Admin 凭据。
4. 日常本机的 `dev:all` 同时运行公开 API 和管理端，继续使用原账号及默认 `NAIWA_REQUIRE_RUNTIME_ROLE=0`。不要在这套环境下切换为只能执行公开操作的角色。

公开角色可以读取业务所需记录、管理 Session 和点赞、更新指定的账号与计数字段。登录和头像选择需锁定记录。PostgreSQL 的 SELECT FOR UPDATE 需要至少一列 UPDATE 权限，所以头像表只授予 `sort_order` 列的更新权限，不允许修改图片路径或启用状态。账号间的访问控制继续由每次 API 请求的 Session 校验负责。参见 [PostgreSQL GRANT](https://www.postgresql.org/docs/current/sql-grant.html) 和 [行锁权限](https://www.postgresql.org/docs/current/sql-select.html)。

## 隔离 PostgreSQL 角色测试

macOS 或 Linux 安装 PostgreSQL 服务端工具后，从 VS Code Terminal 运行单项测试。该测试自行创建临时实例，仅在独立 Unix socket 上运行，退出时停止实例。

```sh
(cd backend && NAIWA_TEST_POSTGRES=1 ../.venv/bin/python -m pytest -q -rs tests/test_runtime_role.py)
```

只有这条角色测试自行创建实例。其他 PostgreSQL 集成测试使用配置的服务器和临时 Schema，完整套件应指向专用测试服务器。集成测试另覆盖了事务结束后超时设置复原、并发点赞、已下架图片、注销账号及写入失败回滚。
