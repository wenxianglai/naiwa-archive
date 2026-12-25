# 前端接入

本目录留给前端伙伴。未初始化框架或 UI。可先复制 [naiwa.ts](./naiwa.ts) 到项目，按 [API 文档](../docs/API.md) 调用，也可以直接读取 [静态样例](../docs/mock/)。

本地服务地址用 `http://127.0.0.1:8000/api/v1`，同源代理用 `/api/v1`。每个页面共享一个客户端实例，跨页面保持同一个浏览器 Cookie。

在 VS Code 的 Tasks: Run Task 选择 `Naiwa: API (PostgreSQL)` 使用真实数据，或 `Naiwa: API (Mock)` 使用 24 张测试图片。二者选一，client 与 API contract 相同。

Phase 3.2 注册、登录、Recovery Code 及头像参见 [User System](../docs/ACCOUNTS.md)。未登录时三个点赞操作均返回 401。

账号展示用 `data.display_name`（如 `小蛙#2`），编辑时用原始 `username`，登录用数字 ID。注册、改密、重置的新密码为 6–15 个字符，登录和当前密码输入框需兼容旧密码（最长 128 个字符）。
