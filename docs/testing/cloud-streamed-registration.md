# 分块注册请求何时消耗配额

在项目根目录打开 VS Code Terminal 的 Bash，使用已安装 `backend/requirements-dev.txt` 的 Python 3.11 环境。仅对下列单条命令设置数据库开关。

```bash
cd backend
NAIWA_TEST_POSTGRES=0 python -m pytest -q -rs tests/test_cloud_streamed_registration.py
# POSIX 环境安装 PostgreSQL 服务端工具后可再运行
NAIWA_TEST_POSTGRES=1 python -m pytest -q -rs tests/test_cloud_streamed_registration.py
```

测试把同一份有效的注册 JSON 补到 32 KiB，在中文昵称的第一个 UTF-8 字符中间分块。两块都送达后，JSON 已能解析，客户端仍未发出请求体结束信号。

1. 在结束信号前暂停并取消客户端任务。暂停时和取消后都不应新增账号、会话或限流记录。
2. 重发并在末尾多送一个空格。此时 JSON 仍合法，但字节数超限，应收到 413，响应禁止缓存，不下发 Cookie，也不消耗配额。
3. 原样发送 32 KiB 并正常结束。应只创建一个账号和一个会话，只计一次注册请求。用新 Cookie 读取 `/me`，昵称须与提交值一致。

请求通过进程内 ASGI 客户端发送，数据库由[合成图库](cloud-gallery.md)提供。PostgreSQL 模式仅使用禁用 TCP 的私有临时实例。取消异步任务与服务端收到 `http.disconnect` 是两条不同路径，本用例只覆盖前者。
