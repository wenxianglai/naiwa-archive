# 已点赞列表的分页与 SQL 次数

在项目根目录打开 VS Code Terminal 的 Bash，激活已安装 `backend/requirements-dev.txt` 的 Python 3.11 虚拟环境。

```bash
cd backend
NAIWA_TEST_POSTGRES=0 python -m pytest -q -rs tests/test_cloud_favorites_reads.py
# 仅在装有 PostgreSQL 服务端工具的 POSIX 环境执行下一行
NAIWA_TEST_POSTGRES=1 python -m pytest -q -rs tests/test_cloud_favorites_reads.py
```

测试复用[合成图库](cloud-gallery.md)的临时数据库和 24 张图片的元数据。PostgreSQL 模式启动禁用 TCP 的临时实例，通过私有 Unix socket 连接。缺少服务端工具时请查看 pytest 的跳过原因。不要全局导出测试开关，其他测试可能连接已配置的数据库。

两个账号都赞过 3、9、15、21 号图片，另有各自独有的点赞。9 号下架后仍保留两条点赞记录。对账号 A，3 号最新，21 号最早，中间 10 张的点赞时间相同，按图片 ID 倒序排列。账号 B 最新的赞是独有的 1 号。

两人分别以每页 3 张和 5 张遍历，检查每页的图片顺序、标签顺序、合集、`total`、`liked_ids` 和末页游标。每页使用新的 Session，仅统计 `Archive.favorites` 执行的 SQL，包含以 `WITH` 开头的查询。

| 数据库 | A / B 可见数 | 首页（共 4 页） | 带游标页（共 7 页） |
| --- | --- | --- | --- |
| SQLite | 12 / 6 | 每页 1 次 | 每页 2 次 |
| PostgreSQL | 12 / 6 | 每页 1 次 | 每页 2 次 |
