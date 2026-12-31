# PostgreSQL 写锁超时后的点赞与注销重试

图库写入持有独占锁时，点赞、取消点赞和注销账号都需要先等待对应的共享锁。如果请求过早占用账号行或图片行，即使最终也返回 500，仍会改变并发写入的锁顺序。

## 在 VS Code Terminal 运行

从仓库根目录打开 Bash，激活已安装 `backend/requirements-dev.txt` 的 Python 3.11 环境。此用例需要 POSIX 系统和 PostgreSQL 服务端工具。

```bash
cd backend
NAIWA_TEST_POSTGRES=1 python -m pytest -q -rs tests/test_cloud_vote_lock_timeout.py
```

用例通过进程内的 ASGI 客户端访问合成图库。[图库 fixture](cloud-gallery.md) 在 PostgreSQL 模式下启动禁用 TCP 的临时实例，校验私有 Unix socket 和数据目录。请把数据库开关限定在单次命令，其他测试可能使用本机配置的数据库。在 SQLite 模式下或缺少服务端工具时，pytest 会显示跳过原因。

## 如何区分超时原因

独立事务调用 `lock_writes`，再锁住三个测试账号和同一张图片。三个客户端分别发起 `PUT /memes/1/like`、`DELETE /memes/1/like` 和 `DELETE /me`，路径均相对于 `/api/v1`。

测试用 `ContextVar` 分开记录每个请求在 SQLAlchemy `handle_error` 中观察到的错误。每个请求必须在持锁连接之外恰好失败一次，且 PostgreSQL 返回锁不可用的 SQLSTATE `55P03`。请求须返回通用的 `500 INTERNAL_ERROR`，不下发 Cookie。

整条失败语句必须是当前服务使用的独立 `SELECT pg_advisory_xact_lock_shared(数字键)` 调用。含有函数名的批量语句或子查询可能先在行锁处超时，单靠函数名和错误码无法区分。若将来改用参数绑定或合并 SQL，需要重新核对等待位置并更新判据。

等待请求的上限为 10 秒。即使超时机制失效，用例也会先退出持锁事务，再等待请求结束。测试不以墙钟耗时判定成功。SQLite 没有对应的 PostgreSQL advisory lock。

## 如何核对恢复结果

开始时只有 B、C 点过赞。锁未释放时仍能读取图片详情，两个赞、点赞归属和三个会话都保持原状。限流计数由独立事务提交，允许正常变化。

| 释放独占锁后，依次用原会话重试 | 点赞账号 | 赞数 | 会话记录所属账号 |
| --- | --- | ---: | --- |
| A 点赞 | A、B、C | 3 | A、B、C |
| B 取消点赞 | A、C | 2 | A、B、C |
| C 注销 | A | 1 | A、B |
| A 再次点赞 | A | 1 | A、B |

在 A 再次点赞前就核对 C 的注销标记和数据库里的精确关联，避免重试补回误删的赞而掩盖问题。A 重放请求后仍只有一条记录。最后用三份原始 Cookie 各自请求 `GET /me`，A、B 应读到自己的账号，C 应收到 `401 AUTH_REQUIRED`。
