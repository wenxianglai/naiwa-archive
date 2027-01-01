# 两个迁移批次共享图片时的回滚

在项目根目录打开 VS Code Terminal 的 Bash，激活已安装 `backend/requirements-dev.txt` 的 Python 3.11 虚拟环境。

```bash
cd backend
NAIWA_TEST_POSTGRES=0 python -m pytest -q -rs tests/test_cloud_batch_overlap.py
# POSIX 环境安装 PostgreSQL 服务端工具后再执行
NAIWA_TEST_POSTGRES=1 python -m pytest -q -rs tests/test_cloud_batch_overlap.py
```

测试用合成 PNG 和实际导出器生成两个 ZIP，按 A、B 的顺序导入同一个临时目标。每包各有两张上架图和两张待审图，其中各一张为两包共享。B 独有上架图的来源 ID 恰好是 A 共享图的目标 ID，测试按图片摘要核对归属。

- B 将两张共享图分别记作 `duplicate` 和 `waiting`，本地凭据只记录 B 新增的两张图。导入和回滚预览、用 A 的报告配 B 的包均不改变目标数据和文件，错配报告必须被拒绝。
- 使用 B 回滚预览的 `reportSha256` 确认后，只有 B 新增的上架图被下架，新增的待审文件进入隔离目录。A 的目标 ID、可见性、原图、两档缩略图、待审文件和验证结果保持不变。
- 再次确认同一次回滚时，操作清单为空，业务表和文件快照与首次回滚后相同。

PostgreSQL 模式复用合成图库测试的临时实例，禁用 TCP，在创建各自的测试 schema 前核对私有 Unix socket、数据目录、角色和库名。缺少服务端工具时请查看 pytest 的跳过原因。请只对以上单条命令设置数据库开关，其他测试可能使用已配置的数据库。
