# 两个登录会话对同一张图片同时点赞和取消

在项目根目录打开 VS Code Terminal 的 Bash，激活已安装 `backend/requirements-dev.txt` 的 Python 3.11 虚拟环境。

```bash
cd backend
NAIWA_TEST_POSTGRES=0 python -m pytest -q -rs tests/test_cloud_vote_order.py
# 在安装 PostgreSQL 服务端工具的 POSIX 环境再执行
NAIWA_TEST_POSTGRES=1 python -m pytest -q -rs tests/test_cloud_vote_order.py
```

只对单条命令设置数据库开关。测试使用进程内 ASGI 客户端和[合成图库](cloud-gallery.md)。PostgreSQL 模式创建禁用 TCP 的临时实例，核对私有 Unix socket 与数据目录后再创建测试 schema。缺少支持时请查看 pytest 的跳过原因。

图片保留 7 个历史赞和另一账号的 1 个赞。同一账号分别注册和登录，获得两个独立会话。两次请求都应实际改变该账号的点赞状态。

| 账号初始状态 | 第一次写入及响应计数 | 第二次写入及响应计数 | 两个会话最终看到的状态 |
| --- | --- | --- | --- |
| 未点赞 | PUT，9 | DELETE，8 | 未点赞 |
| 已点赞 | DELETE，8 | PUT，9 | 已点赞 |

测试先让第二个请求完成独立的限流事务并取得连接。第一个请求写入计数和关联后，在提交前暂停并核对中间状态，再放行第二个请求。两者必须使用不同的数据库连接。

- PostgreSQL 通过 `pg_blocking_pids` 确认第二个连接确实在等待第一个事务。此检查不限定具体锁在哪一行。
- SQLite 在驱动的跟踪回调中观察到第二个 `BEGIN IMMEDIATE` 已开始执行。该信号能证明请求重叠，不能证明 PostgreSQL 行锁行为。

初始状态与最终状态相同。为排除第一次写入回滚、第二次请求什么也没做的情况，测试在两次 `after_flush` 时分别检查计数和关联，并核对两个事务的 `after_commit`。请求结束后再用独立连接检查历史计数和全部点赞关联，用三个会话读取详情及已点赞列表。另一账号的赞应始终保留。

同步点每次最多等待 10 秒，整个异步场景设置 45 秒取消超时。
