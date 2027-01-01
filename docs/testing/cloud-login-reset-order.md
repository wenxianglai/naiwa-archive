# 旧密码登录与密码更新并发

一台设备用旧密码登录（`POST /api/v1/auth/login`），另一台设备同时更新同一账号的密码。用恢复码重置（`POST /api/v1/auth/reset-password`）和登录后改密（`PUT /api/v1/me/password`）各测两种提交顺序。

后一个请求读到账号、尚未验证密码或恢复码时，测试核对已提交会话的 Cookie 摘要、所属账号和有效期。

| 先提交的请求 | 后一个请求验证凭据前的有效会话 | 预期结果 |
| --- | --- | --- |
| 登录 | 原会话、新签发的会话、对照账号会话 | 改密前，新设备用刚收到的 Cookie 请求 `GET /api/v1/me`，应返回 `200` 和本人的资料。改密后，两台设备用各自的旧 Cookie 再请求，均应返回 `401 AUTH_REQUIRED`。 |
| 更新密码 | 仅对照账号会话 | 在途登录返回 `401 INVALID_CREDENTIALS`，不签发 Cookie。 |

四种情况都要求密码更新成功，旧密码重试失败，新密码可登录，对照账号的原会话仍然有效。用新密码登录前后各重放一次旧 Cookie。每次都核对请求确实带上了旧 Cookie，避免把匿名访问的 401 当成撤销成功。

## 在 VS Code Terminal 运行

从仓库根目录打开 Bash，激活已安装 `backend/requirements-dev.txt` 的 Python 3.11 环境。

```bash
cd backend
NAIWA_TEST_POSTGRES=0 python -m pytest -q -rs tests/test_cloud_login_reset_order.py
NAIWA_TEST_POSTGRES=1 python -m pytest -q -rs tests/test_cloud_login_reset_order.py
```

仅对本文件设置数据库开关。用例使用进程内 ASGI 客户端和 `gallery` 临时库。PostgreSQL 需要 POSIX、非 root 账号和本机服务端工具，缺少时查看 pytest 的跳过原因。临时实例禁用 TCP，测试前核验私有 Unix socket 和数据目录。

登录和改密各持有一条连接，通过带超时的事件协调。PostgreSQL 用 `pg_blocking_pids` 确认第二个请求正在等待第一个请求持有的账号行锁。SQLite 在 `BEGIN IMMEDIATE` 处协调写入顺序，只验证单写者下的会话行为。

登录先提交时，改密请求等到新设备收到资料接口的响应后才继续。资料请求使用独立的只读事务，经过正常的 Cookie 解析和会话校验。
