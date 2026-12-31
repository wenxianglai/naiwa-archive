# 同一次分页请求中的读取快照

`GET /api/v1/memes` 处理带游标的请求时，先取游标对应图片的排序值和筛选后的总数，再读取本页图片及点赞状态。这个测试在两次读取之间让另一个连接提交取消点赞，检查一个响应中的字段是否仍来自同一份数据。

## 在 VS Code Terminal 运行

从仓库根目录打开 Bash，激活装有 `backend/requirements-dev.txt` 的 Python 3.11 环境。每次只为这一个测试文件设置数据库开关。

```bash
cd backend
NAIWA_TEST_POSTGRES=0 python -m pytest -q -rs tests/test_cloud_page_snapshot.py
# 在装有 PostgreSQL 服务端工具的 POSIX 环境再执行下一行
NAIWA_TEST_POSTGRES=1 python -m pytest -q -rs tests/test_cloud_page_snapshot.py
```

`gallery` 生成 4 张合成图片的元数据。SQLite 只在测试的临时数据库启用 WAL，使写连接能在读事务未结束时提交。PostgreSQL 使用独立的临时实例和私有 Unix socket，验证应用的 `REPEATABLE READ` 行为。缺少服务端工具时，查看 pytest 的跳过原因。不要把数据库开关全局导出。

## 如何判断结果

新账号只给 4 号图点赞。按 `sort=likes&min_likes=1&limit=1` 浏览时，初始顺序为 3、4、2。保存首页返回的游标，以 3 号图为锚点。

| 使用同一个首页游标 | 总数 | 本页图片 | 点赞数 | 当前账号的 `liked_ids` | 下一页 |
| --- | ---: | ---: | ---: | --- | --- |
| 取消点赞前的基线 | 3 | 4 | 1 | `[4]` | 有 |
| 读取期间取消 4 号图的唯一点赞并提交 | 3 | 4 | 1 | `[4]` | 有 |
| 提交后重新发起请求 | 2 | 2 | 1 | `[]` | 无 |

同步事件只暂停这次分页读取。写请求使用同一账号的另一个本地客户端和独立数据库连接。测试核对写请求成功，并比较整个分页响应。请求结束后重新使用游标时，服务会在新事务中按最新数据计算结果。
