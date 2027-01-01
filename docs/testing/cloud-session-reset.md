# 密码重置失败后的会话与恢复码

在 VS Code Terminal（Bash）从仓库根目录运行。使用已安装 `backend/requirements-dev.txt` 的 Python 3.11 环境。

```bash
cd backend
NAIWA_TEST_POSTGRES=0 python -m pytest -q -rs tests/test_cloud_session_reset.py
# POSIX 环境安装 PostgreSQL 服务端工具后可再运行
NAIWA_TEST_POSTGRES=1 python -m pytest -q -rs tests/test_cloud_session_reset.py
```

用例在进程内给 ASGI 应用挂载 `configure_edge`，请求头和客户端 IP 均为测试值。`gallery` 使用临时 SQLite 库或禁用 TCP 的私有 PostgreSQL 实例。数据库开关仅对上面的单文件命令生效。

同一账号登录两台设备。重置密码时，测试在事务内确认两个凭据哈希已更新、两条会话已删除，然后在提交前抛出模拟的 `OperationalError`。期望返回 `500 INTERNAL_ERROR`、禁止缓存且不下发 Cookie。

入口中间件向标准输出写一条 HTTP 事件。检查字段仅有事件类型、路由模板、方法、状态码和非负的毫秒耗时。响应、标准输出、标准错误和 `app.*` 日志均不得出现测试凭据、客户端 IP、昵称或虚构的 SQL、参数与驱动标记。凭据检查包括请求中提交的原恢复码和回滚前新生成的明文恢复码。范围不含代理和数据库服务端日志。

回滚后原凭据哈希和两台设备的登录状态应保留。用原恢复码重试成功后，两台设备的旧会话失效，旧密码和原恢复码均被拒绝，新密码可登录，对照账号保持登录。
