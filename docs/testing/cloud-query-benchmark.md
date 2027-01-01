# 图库查询基准

在仓库根目录打开 VS Code Terminal 的 Bash，激活已安装 `backend/requirements-dev.txt` 的 Python 3.11 环境。普通测试使用不超过 24 条数据的临时图库，不计时。

```bash
cd backend
NAIWA_TEST_POSTGRES=0 python -m pytest -q -rs tests/test_cloud_query_benchmark.py
# 在装有 PostgreSQL 服务端工具的 POSIX 环境再执行以下命令
NAIWA_TEST_POSTGRES=1 python -m pytest -q -rs tests/test_cloud_query_benchmark.py
NAIWA_TEST_POSTGRES=1 python -m pytest -q -rs benchmarks/cloud_queries.py
```

最后一行显式运行 24 和 2,400 条两档基准。只跑小档时把路径换成 `'benchmarks/cloud_queries.py::test_gallery_benchmark[24]'`。复用[合成图库](cloud-gallery.md)的临时实例，禁用 TCP，核对私有 Unix socket 和数据目录。缺少工具时查看跳过原因。不要全局导出测试开关。改为 `NAIWA_TEST_POSTGRES=0` 可用临时 SQLite 验证流程，不能据此推断 PostgreSQL 性能。

## 测量范围

- 固定 seed 17，仅生成元数据。每 24 张中有 16 张可见，12 张命中文字搜索，6 张同时包含两个指定标签，8 张被当前用户点赞。另有一张图只带一个历史赞，可区分总赞数与个人点赞状态。放大时同步复制标签和点赞关系。两个规模的每页上限分别为 4 和 20，比较改动前后时请固定规模和环境。
- 五条路径各测首页和用首页游标取得的第二页。先根据合成数据用 Python 筛选、排序，核对整页内容、总数、点赞列表和是否还有下一页。每页预热一次，再用新 Session 重复 20 次，每次核对完整响应和 SQL 次数。
- 每档在终端输出一行 JSON。只统计 `Archive.search` 和 `Archive.favorites` 调用期间的 SQL（含 `WITH`）与耗时，包含 ORM 和返回对象构造。建库、事务设置、HTTP、鉴权和查询计划均不计时。P50、P95 取耗时升序的第 10、19 个样本，单位为毫秒。
- PostgreSQL 装载后先更新统计信息。预热时在 API 只读事务内对每条 SQL 单独执行 `EXPLAIN (FORMAT JSON)`，`plans` 只保留根节点类型、估算行数和总代价，以及各类节点的数量。总代价是优化器的估算值，不能当作毫秒数。每档在每次采样前检查 90 秒预算，语句超时 5 秒，`work_mem` 每项操作 4 MB，`temp_file_limit` 每进程 16 MB。

当前后端有评论模型，尚无评论分页读取接口，因此未模拟该路径。

## PostgreSQL 参考结果

在 `b308f01` 上使用共享 Linux 环境、Python 3.11.18 和 PostgreSQL 17.12 连续单独运行三次。每个单元格分别取三次 P50 和三次 P95 的中位数，单位为毫秒。复测时请保留每次的原始读数，CI 不设耗时阈值。

| 路径 | 24 条首页 | 24 条第二页 | 2,400 条首页 | 2,400 条第二页 |
| --- | ---: | ---: | ---: | ---: |
| 列表 | 3.19 / 5.92 | 4.48 / 6.24 | 5.85 / 8.38 | 7.38 / 15.00 |
| 文字相关性搜索 | 29.66 / 37.63 | 48.03 / 63.34 | 60.53 / 74.70 | 102.58 / 135.00 |
| 多标签交集 | 5.98 / 9.08 | 6.06 / 9.90 | 9.79 / 13.40 | 14.26 / 53.31 |
| 已点赞 | 2.96 / 4.83 | 4.21 / 6.67 | 7.73 / 10.95 | 10.65 / 18.82 |
| 点赞排行 | 3.53 / 5.58 | 4.42 / 6.42 | 7.20 / 10.14 | 8.65 / 15.23 |

两档均为首页 1 条 SQL、第二页 2 条 SQL，未发现随每页图片数增长的额外查询。文字搜索耗时最高。2,400 条时，首页计划包含 5 个 `CTE Scan` 节点，第二页的两条计划分别包含 8 个和 7 个。节点数不代表实际执行次数，尚不足以判断瓶颈或调整索引。
