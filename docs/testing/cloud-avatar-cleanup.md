# 替换头像时，清理任务应保留哪个版本

`PUT /api/v1/me/avatar` 写入新的 PNG 后，账号事务仍有可能回滚。此时旧文件有 `.pending` 标记，新文件有 `.upload-pending` 标记。并发清理必须等到上传事务结束，再根据账号实际引用的版本决定保留哪张图。

## 在 VS Code Terminal 运行

从仓库根目录打开 Bash，激活已安装 `backend/requirements-dev.txt` 的 Python 3.11 环境。第二条测试命令需要 POSIX 系统和 PostgreSQL 服务端工具。

```bash
cd backend
NAIWA_TEST_POSTGRES=0 python -m pytest -q -rs tests/test_cloud_avatar_cleanup.py
NAIWA_TEST_POSTGRES=1 python -m pytest -q -rs tests/test_cloud_avatar_cleanup.py
```

用例通过进程内的 ASGI 客户端访问合成图库。[图库 fixture](cloud-gallery.md) 在 PostgreSQL 模式下启动禁用 TCP 的临时实例，校验私有 Unix socket 和数据目录。请把数据库开关限定在单次命令，其他测试可能使用本机配置的数据库。在 PostgreSQL 模式下缺少服务端工具时，pytest 会显示跳过原因。

## 验证时序

测试只为临时应用启用自定义头像。先上传一张红褐色 PNG，再用蓝色 PNG 替换。停用应用定时清理，在第二次上传已经写完文件、事务尚未提交时，用独立线程运行一次真实的 `retry_avatar_cleanup`。

- 从目录读取两份 PNG 和两个标记。此时通过 ORM 查询可能触发自动写入并额外取得行锁，掩盖上传端漏锁的问题。
- PostgreSQL 通过 `pg_blocking_pids` 确认清理连接确实在等待上传连接。SQLite 只验证第二条连接在上传事务结束前发起了 `BEGIN IMMEDIATE`。
- 放行上传事务，等待清理任务完成。成功路径在上传接口自行清理之前就检查目录，避免接口收尾掩盖清理任务的错误。

| 上传结果 | 清理后唯一保留的文件 | 当前账号的头像 |
| --- | --- | --- |
| 提交成功 | 新 PNG | 蓝色 |
| 提交前抛出合成异常，事务回滚 | 旧 PNG | 红褐色 |

两个分支都要求所有临时标记消失。账号的 `custom_avatar` 应与文件名对应，`GET /api/v1/me/avatar` 返回相同字节，解码后整张 256 × 256 图片颜色正确。
