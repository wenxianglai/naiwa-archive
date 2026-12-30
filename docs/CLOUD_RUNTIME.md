# 云端后台、头像和备份

按[发布服务说明](CLOUD_RELEASE.md)打包。后台镜像使用独立持久卷，挂载到 `/data`。API 使用自己的头像卷。只让 Cloudflare Tunnel 访问后台的回环端口 18766，启用 Access 和应用令牌校验。隧道就绪检查在回环端口 20766。不要公开这两个端口。

## 部署前配置

通过平台注入环境变量。构建时提供数据库 CA 公共证书，容器内位置为 `deploy/prod-ca-2021.crt`。确认应用用到的数据库角色、权限、行级安全策略、图片发布队列和已初始化的加密仓库都已就绪。

| 服务 | 配置 |
| --- | --- |
| API 和后台 | 两边的 `AVATAR_API_SERVICE` 都设为 API 的 Railway 私网服务短名，只写小写字母、数字和连字符。端口为 8000。两边使用同一个独立随机密钥 `AVATAR_BACKUP_KEY`，长度至少 48 字节。先补齐这两项再升级。 |
| 后台数据库 | `DB_REF`、`NAIWA_DB_HOST`、`NAIWA_ADMIN_PASSWORD`、`NAIWA_PUBLISHER_PASSWORD`、`NAIWA_BACKUP_PASSWORD`。使用支持会话的连接地址、数据库 postgres、端口 5432 和 verify-full。备份角色须能在只读事务中导出快照。 |
| 后台访问 | `NAIWA_ACCESS_TEAM`、`NAIWA_ACCESS_AUD`、`NAIWA_ACCESS_EMAIL` 和 `TUNNEL_TOKEN`。管理员邮箱用英文逗号分隔，与 Access 策略保持一致。缺少隧道令牌时只启动本机入口。 |
| 后台服务器检查（可选） | 默认检查生产站。仅在预发布站点就绪后为该环境设置 `NAIWA_CHECKS_ENV=staging`。`RAILWAY_GIT_COMMIT_SHA` 为 40 位提交哈希，`NAIWA_DEPLOYED_AT` 为含时区的 ISO 8601 部署时间。这三项只传给后台入口。 |
| 后台存储 | `R2_ACCOUNT_ID`、`R2_BUCKET`、`R2_ACCESS_KEY_ID`、`R2_SECRET_ACCESS_KEY`、`RESTIC_PASSWORD`。需能读取原图、上传待发布文件并操作桶内已有的 Restic 仓库 `backups/naiwa-production-v1`。 |
| 可选的首次收件箱导入 | `INBOX_SEED` 为待导入对象的 SHA-256，`INBOX_NAME` 为文件名经 UTF-8 编码后的 Base64。仅首次读取 `private-transfer/inbox/<摘要>`，核对后移除临时对象和变量。 |

后台启动时检查图库中每张原图的摘要，从私有桶补齐缺失文件。图库为空或原图损坏会停止启动。后台入口必须在未登录时拒绝访问，检查通过后才启动隧道。后台每两分钟暂存一批待发布文件，预览图由单独的发布器处理。

## 备份与本机镜像

每天纽约时间 03:15 备份，重启时补跑。备份从同一个 PostgreSQL 快照导出 public、naiwa_ops 和计数，校验原图，收集收件箱及通过签名读取的头像。备份依赖同卷硬链接。缺少头像时只保留带 `naiwa-partial` 标签的快照并报告失败。

其余快照先标为 `naiwa-pending`。Restic 仓库检查通过后，后台按本次快照 ID 恢复清单和数据库导出文件。清单与原件一致、文件摘要匹配且 `pg_restore` 能读取导出文件后，后台才将标签改为 `naiwa-production` 和 `naiwa-verified`。改标签会生成新 ID，恢复时使用 `restore_verified` 记录中的 `snapshot`。定期在隔离库实际恢复，并按清单核对表行数、文件摘要和缺失头像列表。

需要本机镜像时，在安装了 Restic 的 Windows 主机上用 PowerShell 7 独立进程运行 `pwsh -NoProfile -File deploy/cloud/mirror.ps1`。从密钥管理器注入以下变量，避免在命令行传递密码。

- `RESTIC_REPOSITORY` 和 `RESTIC_PASSWORD` 指向已初始化的本地仓库绝对路径及其密码。
- `RESTIC_FROM_REPOSITORY` 和 `RESTIC_FROM_PASSWORD` 对应远端仓库的 `s3:https://` 地址和密码。
- `AWS_ACCESS_KEY_ID`、`AWS_SECRET_ACCESS_KEY` 用于访问远端仓库。

镜像脚本只复制同时带有上述两个正式标签的最新快照，复制后按原始 ID 核对来源。升级前只有 `naiwa-production` 标签的快照保留在仓库中。首次通过新流程验证前，脚本会报告找不到已验证快照。

## 离线测试

在仓库根目录用已安装后端开发依赖的 Python 3.11 执行。测试覆盖头像访问、图库恢复、备份、权限校验、发布保护和各进程的环境变量，不连接云服务。

```powershell
python -m pytest -q deploy/cloud/tests
```

这些测试不验证真实隧道、云服务凭据、Restic 仓库或 PostgreSQL 的完整恢复。
