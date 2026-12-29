# Phase 4.1A–B · 公开 API、PostgreSQL 权限和账号安全

## 日常开发

在 VS Code 打开项目根目录。现有 `bun run dev:all`、本机账号、端口和数据库 Schema 沿用原配置。4.1A 和 4.1B 都不需要在现有图库执行 SQL、切换账号或运行 Alembic。隔离测试无需启动日常开发服务。

在 VS Code 的 **Terminal → New Terminal** 中运行以下命令即可检查本机的 Python 和 Frontend 规则。示例使用 macOS。

```sh
(cd backend && NAIWA_TEST_POSTGRES=0 ../.venv/bin/python -m pytest -q tests/test_input_limits.py tests/test_accounts.py tests/test_contract.py)
(cd frontend && node --test tests/account.test.mjs)
```

## API Contract

- 注册、改密和重置的新密码允许 6–128 个 Unicode 码点，保留空格，前后端均不截断。当前密码验证仍允许原有的 1–128 个字符。6 位是本项目的兼容下限，建议使用密码管理器生成单独的长密码。单因素登录的建议可参考 [OWASP Authentication](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html)。
- 公开 `/api/v1/` 写操作的 Body 最多 32 KiB，包含 JSON 编码开销。按实际接收字节数校验，包括没有 Content-Length 的分块请求。现有账号请求只接受一个扁平对象，拒绝重复字段、嵌套值和额外字段。退出及点赞操作无需 Body。无效 UTF-8 Body 返回 400，超出大小返回 413，其余输入校验失败通常为 422。沿用 `INVALID_ARGUMENT` 和现有错误结构。
- 查询字符串按 URL 编码后限 16 KiB，保留多次 `tag` 和 `exclude_tag`。搜索长度 80、标签和合集 40、每组筛选最多 10 项、每页最多 50 张、Cursor 最长 256。Tag、Series 和图片名称的共享校验也用于 Local Admin 和导入。单引号、百分号、下划线及中文标点可以作为普通文本输入。
- Local Admin 的文件上传、批量审核和导入不经过公开 API 的 JSON 限制。后续对接可选头像上传时，要单独定义二进制请求的路由、大小和解码规则，并复测 `/api/v1/me` 的账号规则。
- 数据库异常对外统一返回 `500 INTERNAL_ERROR`。诊断时只在可信的本机环境查看错误，避免保存密码、恢复码、Cookie 或带参数的 SQL。

## Phase 4.1B · Authentication 与 Session

- 新密码的离线 Blocklist 在 Backend 执行，比较时对完整密码做大小写折叠，拒绝命中值和纯空白。保存和验证仍用原始输入及 Argon2id。现有账号可以使用原密码登录或验证身份。Blocklist 只覆盖少量高频值，不查询外部泄露数据库。参见 [NIST SP 800-63B](https://pages.nist.gov/800-63-4/sp800-63b.html#passwordver)。
- Session 有效期固定 30 天，数据库只保存随机 Token 的摘要。Cookie 使用 HttpOnly、SameSite=Lax 和 Path=/api/v1。HTTPS 请求或全 HTTPS 的 Origin 配置自动设置 Secure。生产环境显式设置 `NAIWA_SECURE_COOKIE=1`，并在代理和应用之间正确传递 HTTPS 信息。
- 注册或登录时在同一事务中撤销浏览器旧 Session、清理过期记录，并为新 Session 留出名额。并发登录通过账号行锁串行处理。按签发先后保留最多 5 个有效 Session。已有超过 5 个的账号下次成功登录时收敛到上限，无需批量清理。
- 「退出所有设备」仅根据当前有效 Cookie 确认账号。改密、找回密码、注销账号也会撤销该账号全部 Session。找回密码需要最新 Recovery Code，成功后换发新码。主动换码需验证当前密码。普通改密保留原码。
- 用两个独立浏览器登录同一临时账号，在一个浏览器里依次选择「编辑资料 → 退出登录 → 退出所有设备」。两边刷新后都应回到访客状态。重新登录后选择「仅退出当前设备」，另一个已登录的浏览器应保持在线。完整调用见 [账号文档](ACCOUNTS.md)。

## 数据访问和事务

用户输入作为 SQLAlchemy 绑定值，排序只使用约定枚举对应的列。不要将请求中的列名、方向或文本拼进 SQL。搜索和标签的回归测试会检查数据库收到的语句与实际匹配结果。参见 [OWASP SQL Injection Prevention](https://cheatsheetseries.owasp.org/cheatsheets/SQL_Injection_Prevention_Cheat_Sheet.html)。

公开 API 的 PostgreSQL 查询事务采用 REPEATABLE READ 和 READ ONLY。写事务沿用现有锁和唯一约束。两种事务都设置单条语句 5 秒、单次等锁 2 秒的初始上限。SET LOCAL 在事务结束后失效，不影响后续连接的管理操作、备份或 Migration。它们不限制完整 HTTP 请求或外部模型耗时。部署前需用实际数据测试慢查询和并发写入。参见 [PostgreSQL Timeout 配置](https://www.postgresql.org/docs/current/runtime-config-client.html)。

## 可选的独立部署配置

下列脚本为全新专用 PostgreSQL 环境提供 `pg_0008` 权限模板。它们不在应用启动或 Migration 中自动执行。角色名在整个 PostgreSQL 实例内共享。已有同名角色或已由其他账号建表的数据库需先核对对象所有权，避免混用。云服务提供的授权范围在部署阶段单独确认。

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
