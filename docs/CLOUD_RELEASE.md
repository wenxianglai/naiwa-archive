# 独立发布服务

发布服务从公开仓库读取 `main`，只处理已通过 `ci.yml` 和 `python.yml` 的推送提交。它不会推送 Git、运行数据库迁移或自动修改发布基线。只有受信任的维护者可以合并到受监控分支。

## 构建发布镜像

在已审核、已合入 `main` 的干净提交上，从仓库根目录运行。环境变量 `CA_PEM` 指向仓库外的一张数据库公共 CA 证书，`RELEASE_CONTEXT` 指向仓库外尚不存在的新目录。

```sh
python deploy/cloud/prepare.py --ca "$CA_PEM" --output "$RELEASE_CONTEXT"
docker build -t archive-release "$RELEASE_CONTEXT"
```

核对脚本打印的提交号。构建目录只包含指定的启动文件、打包脚本、依赖清单、Worker 配置、提交号和公共证书。只将此目录交给发布服务。真实凭据、备份、图库、历史发布状态和本机补丁都不进入镜像。更换数据库 CA 时需重新构建。

## 配置

仅在发布服务的环境变量中提供参数。

| 变量 | 内容 |
|---|---|
| `RELEASE_REPOSITORY` | 公开 GitHub 仓库，格式为 `owner/repo` |
| `RELEASE_PROJECT_ID`、`RELEASE_ENVIRONMENT_ID` | 审核过的目标项目及环境 UUID，发布时与 Railway 自动注入的标识核对 |
| `VITE_TURNSTILE_SITE_KEY` | 前端构建使用的公开站点密钥 |
| `CHECK_ONLY` | 默认值 `1` 只检查 CI、构建和 Worker 预演。显式设为 `0` 才允许持续发布 |
| `RELEASE_API_ORIGIN`、`RELEASE_SITE_ORIGIN`、`RELEASE_ADMIN_ORIGIN`、`RELEASE_ACCESS_ORIGIN` | API 源站、公开站、管理站、Access 租户的 HTTPS 根地址，均不带路径 |
| `DEPLOY_PROJECT_TOKEN`、`CF_ACCOUNT`、`CF_WORKER_TOKEN` | 指定 Railway 环境的项目令牌、Cloudflare 账号和 Worker 发布令牌 |
| `DEPLOY_STATE` | 发布服务的私有 JSON 状态。沿用已核实的已部署版本、服务摘要和 Worker 版本 |

先以检查模式运行镜像。它会联网读取仓库、CI 结果和依赖，不更新生产服务。正式发布前核对 `wrangler.toml` 中的域名、Worker 和存储桶。Railway 服务名固定为 `release`、`api`、`publisher` 和 `admin`。在 API 与后台配置相同的 `AVATAR_API_SERVICE` 服务短名和 `AVATAR_BACKUP_KEY`，不要将这些变量传给前端。

持续发布适用于已经就绪的环境。首次接管时先核实线上正在运行的完整提交号，以该值设置 `DEPLOY_STATE` 中的 `sha`。仅在确认需要重发同一版本时设置 `initial_release` 为 `true`。不要用最新分支头覆盖老环境的真实发布记录。

## 发布与故障处理

在 Railway 的 Deployments 中，发布服务上传的版本按 `PR #编号 标题 · 服务名 · 提交号前 12 位` 显示。一次轮询包含多个合并时，标题取本次发布的 `main` 最新提交对应的 PR。GitHub 查询失败时，从常规合并或压缩合并的提交说明读取编号和标题。没有可识别的 PR 时显示 `main` 和提交摘要。

内容未变的服务会沿用原部署。仅更新网站时，在 Railway 的 `release` 服务日志里搜索 PR 编号，再核对同一轮的 `release complete` 和提交号。历史部署保留原名称。

服务每轮结束后等待五分钟。发布前后检查源站就绪、未授权直连限制、公开图库访问和管理端 Access 跳转。所有检查通过后，按内容摘要依次更新 API、定时发布器和后台，最后切换 Worker。每项成功后保存进度，主分支改变时停止后续发布。中断不会自动回滚已经上线的服务。

同一提交连续尝试三次后暂停。先核实失败服务和已完成步骤，再由维护者处理。非快进历史、迁移、数据库脚本、后台鉴权、部署配置或依赖的变化需要人工复核。复核通过后，按新提交重新生成镜像并保留原有发布进度。若涉及数据库结构，须先独立完成备份、恢复演练、版本兼容性检查及必要迁移。

本地使用已安装后端开发依赖的 Python 运行 `python deploy/cloud/tests/test_release.py`。测试替代云端调用，不需要真实项目或令牌。
