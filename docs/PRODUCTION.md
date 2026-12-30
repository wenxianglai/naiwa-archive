# 生产适配

公开站点使用 Cloudflare Worker 转发请求。后台只监听维护机的回环地址，经独立 Tunnel 和 Cloudflare Access 登录。公开站点的 `/admin` 不提供后台。

## 发布前检查

1. 从 GitHub 的 `main` 检出同一提交。在隔离目录构建，有本机兼容补丁时先执行 `git apply --3way`。合并冲突、数据库版本不兼容或测试失败时，保留线上版本。
2. 按仓库说明运行前后端测试、`npm run build` 和 `npm run build:admin`。网站构建时提供公开的 `VITE_TURNSTILE_SITE_KEY`。它必须与 Worker 中的验证密钥配对。后台的构建产物只放到管理进程下。
3. Railway 两个服务都以 `backend` 为构建目录，使用 `Dockerfile.railway`。API 使用 `railway.toml` 和 `/readyz`，挂载头像卷到 `/data`。发布器使用 `railway.publisher.toml` 和 `INSTALL_PUBLISHER=1`。不要把 API 健康检查用于定时任务。
4. 管理端使用 `requirements-access.txt`，在后端目录启动 `python -m uvicorn admin.access:create_portal --factory --host 127.0.0.1 --port 18766 --no-proxy-headers --no-access-log`。Tunnel 只转发管理子域，启用 Protect with Access。配置 `NAIWA_ACCESS_TEAM`、`NAIWA_ACCESS_AUD` 和按英文逗号分隔的 `NAIWA_ACCESS_EMAIL`。Access 策略与应用邮箱名单应一致。
5. 用无会话客户端检查后台是否跳转到 Access，直接访问管理端口应返回 403。用管理员账号核对图库、缩略图和在架数。正式站点需验证登录、图片读取和下架后的访问限制。

## 运行环境

部署适配器依赖既有生产数据库的 `naiwa_ops.revision` 和 `naiwa_ops.publish`、受限数据库角色、私有媒体桶与独立凭据。它们不会由应用启动过程自动创建。使用 `NAIWA_PRODUCTION=1`、`NAIWA_DB_SSLMODE=verify-full` 和受信任的 CA，分别配置 API、发布器和管理端账号。

Worker 需要 `RAILWAY_ORIGIN`、`TURNSTILE_SECRET` 和 `ORIGIN_SECRET`。最后一项对应 API 的 `NAIWA_ORIGIN_SECRET`。发布进程需要桶名、R2 账号标识和限桶访问密钥。只将这些值保存在部署平台或维护机的加密存储里。
