# 全设备登出与正在处理的昵称修改

同一账号已在两台设备登录。设备 A 发起 `PATCH /api/v1/me` 修改昵称，设备 B 在修改写入前通过 `POST /api/v1/me/logout-all` 撤销所有会话。测试检查撤销提交后，在途请求能否继续写入。

## 在 VS Code Terminal 运行

从仓库根目录打开 Bash，激活装有 `backend/requirements-dev.txt` 的 Python 3.11 环境。每次只为这一个测试文件设置数据库开关。

```bash
cd backend
NAIWA_TEST_POSTGRES=0 python -m pytest -q -rs tests/test_cloud_logout_race.py
# 在装有 PostgreSQL 服务端工具的 POSIX 环境再执行下一行
NAIWA_TEST_POSTGRES=1 python -m pytest -q -rs tests/test_cloud_logout_race.py
```

用例只访问进程内的 ASGI 应用。它使用合成账号和临时数据库。PostgreSQL 通过 `gallery` 启动临时实例，禁用 TCP 并检查私有 Unix socket 和数据目录。缺少服务端工具时，查看 pytest 的跳过原因。不要把数据库开关全局导出。

## 两种数据库的时序

- **PostgreSQL**　设备 A 已读到会话所属用户，在尝试锁定用户行之前暂停。设备 B 完成全设备登出后，A 再获取用户锁。此时必须重新确认会话仍然有效。
- **SQLite**　写事务使用 `BEGIN IMMEDIATE`，同一时刻只能有一个写者。设备 A 在限流事务结束后、业务写事务开始前暂停。设备 B 先提交，A 随后检查会话。此场景验证入口处的撤销行为，锁后复查由 PostgreSQL 用例验证。

## 验收条件

设备 B 成功登出，设备 A 的在途修改返回 `401 AUTH_REQUIRED`。两台设备各自保留的一份旧会话再次访问 `GET /api/v1/me` 时都应得到 401。数据库里的昵称不变，原账号不再有会话，独立对照账号仍可读取自己的资料。测试期间两个客户端分别持有独立连接，并用带超时的事件控制顺序。
