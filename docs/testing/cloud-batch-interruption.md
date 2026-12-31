# 回滚在建立硬链接后中断

在项目根目录打开 VS Code Terminal 的 Bash，激活已安装 `backend/requirements-dev.txt` 的 Python 3.11 虚拟环境。测试需要 POSIX 和支持硬链接的临时文件系统。

```bash
cd backend
NAIWA_TEST_POSTGRES=0 python -m pytest -q -rs tests/test_cloud_batch_interruption.py
# 安装 PostgreSQL 服务端工具后再执行
NAIWA_TEST_POSTGRES=1 python -m pytest -q -rs tests/test_cloud_batch_interruption.py
```

仅对单条命令设置数据库开关，其他测试可能连接已配置的数据库。PostgreSQL 模式启动禁用 TCP 的临时实例，父子进程各用自己的连接，核对私有 Unix socket、数据目录、数据库、角色和目标 schema。平台或工具不满足条件时，查看 pytest 的跳过原因。

## 验证步骤

1. 用合成图片导入一个批次。回滚预览列出一张需要下架的图和两张待隔离的图。目标中另有一张同内容、不同标注的图，应始终保留。
2. 单独启动 Python 子进程确认回滚。在删除第一张待审图原名之前，子进程通过 Python 审计事件通知父进程。父进程用 `samefile()` 确认 Inbox 和隔离目录中的两个名字指向同一文件，然后只终止并回收这个子进程。事件等待和进程回收每次最多 30 秒，异常时也会清理。
3. 检查业务表未改变、备份与原包和报告一致，且没有 `completed.json`。SQLite 可能需要恢复事务日志，数据库按业务行比较。
4. 用原报告再次预览，按此次预览的 `reportSha256` 确认。核对下架范围、两份待审文件的内容和链接数、完整的完成记录。再次重放应返回空操作清单，业务表和文件快照保持不变。
