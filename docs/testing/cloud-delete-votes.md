# 账号注销期间，保留另一人的点赞

一张图片有 7 个历史赞，账号 A 和 C 各点过一次赞。A 发起 `DELETE /api/v1/me` 注销账号，B 在 A 扣减计数之前对同图发起 `PUT /api/v1/memes/1/like`。若 A 读取了旧计数再覆盖 B 的更新，点赞关联和总数就会不一致。

## 在 VS Code Terminal 运行

从仓库根目录打开 Bash，激活已安装 `backend/requirements-dev.txt` 的 Python 3.11 环境。第二条测试命令需要 POSIX 系统和 PostgreSQL 服务端工具。

```bash
cd backend
NAIWA_TEST_POSTGRES=0 python -m pytest -q -rs tests/test_cloud_delete_votes.py
NAIWA_TEST_POSTGRES=1 python -m pytest -q -rs tests/test_cloud_delete_votes.py
```

用例通过进程内的 ASGI 客户端访问合成图库。[图库 fixture](cloud-gallery.md) 在 PostgreSQL 模式下启动禁用 TCP 的临时实例，校验私有 Unix socket 和数据目录。请把数据库开关限定在单次命令，其他测试可能使用本机配置的数据库。在 PostgreSQL 模式下缺少服务端工具时，pytest 会显示跳过原因。

## 如何重现交错

1. A 完成独立的限流事务，取得业务连接后暂缓开始写入。这样可以让 B 先完成自己的限流检查。
2. B 在另一条连接上取得图片锁并计算点赞结果，暂缓提交。此时允许 A 继续注销。
3. PostgreSQL 通过 `pg_blocking_pids` 确认 A 正在等待 B。SQLite 在写事务开始时串行化写入，测试只确认 B 尚未提交时，A 已经发起 `BEGIN IMMEDIATE`。同步等待上限为 10 秒。
4. B 提交后，A 扣除自己的赞。重新打开数据库会话核对点赞关系和计数。

## 预期结果

| 时点 | 账号点赞 | 历史赞 | 总数 |
| --- | --- | ---: | ---: |
| 初始状态 | A、C | 7 | 9 |
| B 的点赞响应 | A、B、C | 7 | 10 |
| A 注销完成 | B、C | 7 | 9 |

注销后用 A 原来的 Cookie 再次点赞应返回 `401 AUTH_REQUIRED`。B 重放点赞请求仍得到 9 个赞。C 查看详情仍能看到自己已点赞。最终只有 B 和 C 的会话及点赞关联保留。
