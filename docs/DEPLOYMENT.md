# Railway 与 Cloudflare · 待部署方案

当前仅有本地开发环境。以下分工是建议，尚未开通或发布任何服务。

[![部署草案中，浏览器从 Cloudflare Pages 加载页面，Worker 将接口请求转给 Railway 的 FastAPI，后者访问数据库和图片卷。](diagrams/deployment.svg)](diagrams/deployment.svg)

上线前按 [API & Browser Security](SECURITY.md#browser-security) 设置全 HTTPS 的 NAIWA_ORIGINS，验证代理可信范围、Origin 透传与 Cookie 路径。线上关闭 /openapi.json，请勿将本机开发脚本的 Swagger 探测用作线上健康检查。

图中以 Worker 代理为例。登录时，代理还要把 API 响应里的 `Set-Cookie` 传回浏览器。管理后台仍在维护者的电脑上运行，公网请求不会经过它。

- [Cloudflare Pages](https://developers.cloudflare.com/pages/) 托管前端。浏览器请求同源 `/api/v1`，可用 Pages Functions 或 Worker 代理到 Railway，转发查询参数、Cookie 和 Set-Cookie。避免共享缓存含 liked_ids、已点赞或个人状态的响应。联调时重点验证点赞后的刷新、下载和跨域行为。
- [Railway FastAPI](https://railway.com/guides/fastapi) 运行公开 API，配套 [Railway PostgreSQL](https://docs.railway.com/databases/postgresql)。当前 backend/Dockerfile **只启动 Mock API**。上线前单独准备 production build，包含 migrations，按部署环境设置 NAIWA_DB_HOST、PORT、NAME、USER、PASSWORD 各项完整的 NAIWA_DB_* 变量，执行 Alembic upgrade，再以 app.main:app 监听平台端口。
- [Railway Volume](https://docs.railway.com/volumes) 可先挂载在 NAIWA_STORAGE 对应目录。以后选择 [Cloudflare R2](https://developers.cloudflare.com/r2/) 时要实现相应的存储读取与发布逻辑。切勿假设现有代码已支持 R2。
- 8765 只供维护者本机使用。后续需要单独设计本机图库到线上服务的发布流程，避免全库覆盖线上点赞和账号。上线前用目标地区的手机网络实测图片加载、API 和 Cookie。
