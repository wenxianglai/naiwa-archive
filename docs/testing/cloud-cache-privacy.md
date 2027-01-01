# 公开版本校验与个人点赞

在 VS Code Terminal（Bash）从仓库根目录运行，使用已安装 `backend/requirements-dev.txt` 的 Python 3.11 环境。

```bash
cd backend
NAIWA_TEST_POSTGRES=0 python -m pytest -q -rs tests/test_cloud_cache_privacy.py
# POSIX 环境安装 PostgreSQL 服务端工具后可再运行
NAIWA_TEST_POSTGRES=1 python -m pytest -q -rs tests/test_cloud_cache_privacy.py
```

两个合成账号各赞一张图。相同搜索命中公开版本时，匿名请求返回空体 304。带会话的请求应跳过版本查询，返回 `private, no-store` 和各自的 `liked_ids`。退出后重发旧 Cookie，搜索结果不再标记个人点赞，`/me/likes` 返回 401，另一账号的点赞仍可见。

测试用进程内 ASGI 客户端和 `gallery` 的临时 SQLite 或私有 PostgreSQL 实例。公开版本由本地替身提供。检查后端标准输出中的 HTTP 事件仅含事件名、路由模板（路由前可为空）、方法、状态码和耗时。未运行 Worker 或外部缓存。
