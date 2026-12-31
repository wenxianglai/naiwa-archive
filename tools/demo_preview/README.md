# 换端口试用示例图库

默认启动命令把网站 API 指向 8000。这个端口被保留，或想同时打开两份示例时，可以让 Vite 和 API 一起换端口。

在 Git 仓库根目录运行。需要 Node.js 24、`frontend/` 已安装的 npm 依赖和装有 [后端依赖](../../backend/requirements.txt) 的 Python 3.11。Windows PowerShell 将 `.venv/bin/python` 换成 `.venv\Scripts\python.exe`。

```sh
.venv/bin/python -I -S tools/dev_diagnostics/check.py --preview-ports 5184 8117
.venv/bin/python tools/demo_preview/run.py --web-port 5184 --api-port 8117
```

等终端显示图片数量，打开 `http://127.0.0.1:5184/`，搜索“海边”，打开 `NW-000003`。同一地址加 `/admin/` 可查看示例后台。后台的“查看网站”固定指向 5173，换端口后请从原标签页回到图库。

按 Ctrl+C 关闭两个服务。只想检查 HTTP 转发时，在第二条命令末尾加 `--check`。启动器会核对后台临时目录、图片总数和缩略图，然后自动退出。它不会启动浏览器。

省略端口参数时，网站使用 5173，API 使用 8100。端口冲突会停止启动。即使 6000 空闲，浏览器也会拦截这个地址。启动器和诊断工具共用一份[网站端口限制清单](blocked_web_ports.txt)，列出 [Fetch 标准](https://fetch.spec.whatwg.org/#port-blocking)中位于 1024–65535 的受限端口。只有网站端口受此限制，API 请求由 Vite 转发。

## 哪些改动会保留

- 后端从 Git 跟踪的工作区源码和示例文件启动。启动器把这些文件复制到临时目录，不带入仓库的 `.env`、真实收件箱或图库。后端改动需重启，前端仍使用工作区里的 Vite 热更新。
- 临时账号、点赞和图库改动随服务关闭而清除。启动器隐藏了示例账号的随机密码，可以先以访客浏览，或注册临时账号。
- 浏览器可以保留草稿，同一主机的 Cookie 也会跨端口发送。要同时试两份图库，请使用不同的浏览器配置文件。端口不同并不能隔离登录状态。

服务只监听 IPv4 回环地址。预览沿用网站和后台，浏览器可能请求外部字体，后台的联网下载功能仍在。请只在可信代码上运行，勿将后台端口公开。

运行 `.venv/bin/python -B -m unittest discover -s tools/demo_preview` 可单独测试启动器。测试使用临时 Git 仓库，不启动图库。
