# 密码重置失败后的会话与恢复码

在 VS Code Terminal（Bash）从仓库根目录运行。使用已安装 `backend/requirements-dev.txt` 的 Python 3.11 环境。

```bash
cd backend
NAIWA_TEST_POSTGRES=0 python -m pytest -q -rs tests/test_cloud_session_reset.py
# POSIX 环境安装 PostgreSQL 服务端工具后可再运行
NAIWA_TEST_POSTGRES=1 python -m pytest -q -rs tests/test_cloud_session_reset.py
```

用例只访问进程内 ASGI 应用。`gallery` 使用临时 SQLite 库或禁用 TCP 的私有 PostgreSQL 实例。数据库开关仅对上面的单文件命令生效。

同一账号登录两台设备。重置密码时，测试在事务内确认两个凭据哈希已更新、两条会话已删除，然后在提交前抛出模拟的 `OperationalError`。期望返回 `500 INTERNAL_ERROR`、禁止缓存且不下发 Cookie。检查响应和捕获的应用日志中没有合成凭据、昵称或虚构的 SQL、参数与驱动标记。范围不含代理和数据库服务端日志。

回滚后原凭据哈希和两台设备的登录状态应保留。用原恢复码重试成功后，两台设备的旧会话失效，旧密码和原恢复码均被拒绝，新密码可登录，对照账号保持登录。
