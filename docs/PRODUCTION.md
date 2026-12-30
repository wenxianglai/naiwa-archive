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

<a id="health"></a>
## Admin Health Check

部署时同步更新 Admin Backend 与 `npm run build:admin` 的产物。通过 Access 进入 **服务器 → 系统状态**。管理端专用 `GET /checks/health` 返回环境、目标、检查时间和各项结果。原有 `GET /checks` 继续返回 website、running、writes，公开 API Contract 不变。

- 使用 `admin.access:create_portal` 或设置 `NAIWA_PRODUCTION=1` 时，检测目标固定为 `https://naiwa-archive.com`。仅在已准备好独立预发布站点的环境中显式设置 `NAIWA_CHECKS_ENV=staging`，它会将目标切换到 `https://staging.naiwa-archive.com`，不会创建该站点。Production 请留空。
- 两个云端环境都通过 HTTPS 检查首页和公开 API，不跟随重定向，不转发管理员 Cookie。详细测试仅可读取预设的 GET 接口。账号写操作和入库写盘测试在 Backend 同时禁用。
- 图片分发检查从列表选取一张真实图片并核对响应类型、文件头，命中 CDN 时不能证明 R2 回源正常。空图库跳过该项。数据库检查读取图库及可用的 Alembic 版本，无权查看版本时会单独注明。
- 发布队列只读 `naiwa_ops.publish`，显示等待总数与积压情况。无权查看时显示灰色。队列为空不能证明 publisher 进程在线，最近一次实际执行结果仍以 Railway Logs 为准。
- 可选的部署信息来自 Admin 运行环境。`RAILWAY_GIT_COMMIT_SHA` 为 40 位 Git SHA，`NAIWA_DEPLOYED_AT` 为含时区的 ISO 8601 时间。缺少或格式异常时隐藏，检查时间始终独立显示。
- 排查时先看哪一项失败。首页正常但 API 失败可核对 Worker 转发与 API 日志。图片单项失败可核对发布队列及图片存储。HTTP 429 表示限流，稍后重试。后台本身无法启动时仍应使用平台日志和 API 的 `/readyz` 诊断。
