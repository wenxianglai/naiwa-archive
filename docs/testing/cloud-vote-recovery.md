# 点赞事务中断与并发重试

在项目根目录打开 VS Code Terminal 的 Bash，激活已安装 `backend/requirements-dev.txt` 的 Python 3.11 虚拟环境。

```bash
cd backend
NAIWA_TEST_POSTGRES=0 python -m pytest -q -rs tests/test_cloud_vote_recovery.py
# 仅在安装了 PostgreSQL 服务端工具的 POSIX 环境执行下一行
NAIWA_TEST_POSTGRES=1 python -m pytest -q -rs tests/test_cloud_vote_recovery.py
```

两条命令只调用进程内的 ASGI 应用。测试在导入应用时隔离本机配置，生成一张 PNG 和两个账号。PostgreSQL 模式复用[合成图库的隔离逻辑](cloud-gallery.md)，临时清除继承的 `PG*` 设置，校验临时实例的私有 Unix socket 和数据目录，再释放启动连接池并使用独立 schema。服务端工具不可用时，查看 pytest 的跳过原因。请勿向整个终端导出测试开关，其他测试可能连接已配置的数据库。

## 如何判断结果

1. 分别对点赞和取消点赞发起请求。等计数和关联都写进事务，再暂停提交。用另一个连接和详情接口确认读到的仍是原状态。
2. 在当前 Session 的 `after_flush` 回调中模拟数据库异常。请求应返回脱敏的 500，回滚后计数、7 个历史赞和账号关联必须完整保留。
3. 同一账号发出两次重试，另一个账号同时操作。三个请求分别取得连接，在业务事务加锁前用 Barrier 同步。两人点赞后总数应为 9，两人取消后应为 7。再次重放请求时，计数与各自的已点赞列表保持一致。

等待同步信号的上限是 10 秒。请求场景运行 45 秒后触发取消，等待其他请求退出和数据库清理还可能需要额外时间。测试不指定哪个账号先提交。它覆盖提交前的失败，未模拟提交完成后丢失响应或进程崩溃。
