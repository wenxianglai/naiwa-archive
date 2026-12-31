# 人工审核与云端协作

适用范围为 [#112](https://github.com/wenxianglai/naiwa-archive/pull/112) 的本机辅助工具和 [#155](https://github.com/wenxianglai/naiwa-archive/pull/155) 的云端模型队列。两条分支可以分别评审。只有包含 #155 的管理端才提供「跑模型」。同事的设备安装、权限和回传步骤见[操作手册](https://github.com/wenxianglai/naiwa-archive/blob/cloud/admin-model-review/docs/MODEL_REVIEW.md)。

**管理员可以随时审核并通过有效的待审原图。** 角色、水印和清晰度判断只供参考。收到否定判断、缺少报告、扫描失败、设备离线或识别仍在运行时，单张和批量通过都可用。管理员也可以退回。任何模型都不会替人作出决定。

## 评审发现与修订

评审起点为 `main` 的 `5a45741`、#112 的 `a58bd7d` 和 #155 的 `14be8d6`。原始 #112 与主线有 2 个冲突文件，与 #155 有 19 个。复核同时覆盖了没有产生 Git 冲突的行为差异。

| 原有风险 | 修订后的边界 | 复核入口 |
| --- | --- | --- |
| 报告缺失、过期、损坏或误报会阻止通过，正在修复也可能阻止批量操作 | 通过原图只依赖人工确认、有效文件和当前审核状态。预览提示继续显示。显式选用修复图时必须单独确认当前预览 | `admin/inbox.py`、`admin/restore.py`、`test_restore_admin.py` |
| 换图、重新上架和撤销合并同样受模型限制 | 保留摘要、文件完整性和并发版本检查，解除对模型报告的依赖。人工选择修复图仍验证原件、当前复核记录和预览字节 | `admin/manage.py`、`test_manage.py`、`test_merges.py` |
| 本机自动扫描、旧脚本及云端设备可能同时处理同一张图 | 云端不启动本机自动审核和修复，拒绝直接触发推理。独立的识别脚本写建议，不因否定判断而移动图片。本机仍可选择轻量扫描和修复预览 | `admin/server.py`、`scripts/ask_model.py`、`test_admin_health.py`、`test_light_review.py` |
| 旧上传页可直接发布，断线重试后可能丢失撤销凭据或覆盖草稿 | 网页和 #112 的批量导入均只送审。云端旧直发请求返回 409。重试仅对同一操作和同一文件返回原凭据。撤销不删除后来重新加入的副本。导入时若中断发生在文件入队前，恢复原清单草稿。文件已入队时保留新草稿 | `admin/inbox.py`、`test_dashboard.py`、`admin-review.test.mjs` |
| 改名底层写入函数会破坏主线迁移和并发测试 | 保留 `app.services.ingest.ingest`，审核路由显式接收该写入函数。只送审的 CLI 不调用它。保留主线图片预览和 API 测试 | `admin/server.py`、`test_live_api.py`、`test_ingest.py` |
| 晚到的建议会重排正在看的图片，或者改变已预览的标注 | 共享摘要定位、保留人工输入和明确清空。批量确认使用预览值。图片、人工草稿及重复关系变化时仍需核对。#155 的旧任务不能改写已处理的图片 | `features/review/`、`admin-analysis.test.mjs`、`admin-scan.test.mjs` |
| 本机修复子进程超时后，关闭进程可能掩盖原始异常 | 保留超时信号，正常结束时仍检查异常退出。测试分开核对启动、读取和关闭，生产时限不变 | `admin/restore.py`、`test_restore_admin.py` |

## 手工验收

在隔离的空图库里用几张不同的合成 JPEG 或 PNG 复核，避免在真实图库试发。

1. 不配置模型，从「图片」和「审核」分别上传。检查只在待审队列出现。使用 #155 时，其他管理员也能在「跑模型」看到同一批待审图。
2. 直接通过一张原图，再预览并批量通过另外几张。核对图库中的字节、名称、合集和标签。用缺失、损坏和标出水印的报告重复这一步。
3. 在本机查看修复预览。预览过期后提交该修复图应被拒绝，仍可重新审核并通过原图。将待审文件换成不同字节，旧审核操作应当失败。
4. 模拟设备在线并领取一张图。管理员先通过、退回或撤销上传，再回传旧结果，应收到 409。等待结果期间编辑或清空表单，确认内容保持不变。另一次让结果先到，核对未编辑字段的预填。
5. 模拟上传响应丢失，再重试同一操作。撤销只影响本次仍待审的文件。重新送审同一原图后，旧的撤销凭据和未完成的任务均不可复用。
6. 重新上架、换图及撤销合并时分别检查有效文件与过期状态。有效的人工作业无需模型报告，文件缺失、变化和真实重复冲突仍会被拦截。

## 分支与上线核对

拉取对应引用后，在有共同历史的完整仓库中用下列命令只计算合成树。它们不会移动分支或创建合并提交。每条命令应返回成功且只输出树摘要。若任一分支更新，重新核对三组结果并测试合成树。

```sh
git merge-tree --write-tree --name-only origin/main origin/codex/require-watermark-admin-approval
git merge-tree --write-tree --name-only origin/main origin/cloud/admin-model-review
git merge-tree --write-tree --name-only origin/codex/require-watermark-admin-approval origin/cloud/admin-model-review
```

使用项目现有的 SQLite 测试和独立 PostgreSQL 测试库，运行上表后端回归及主线迁移测试。前端在 `frontend/` 运行 `npm test`、`npm run build` 和 `npm run build:admin`。实际结果、跳过项与提交号记录在各 PR 的说明中。

由维护人按原有审核流程一同发布前后端。不要在云端安装本机推理依赖。#155 涉及 Access 和进程管理配置，需要单独审核。要暂停设备接入，移除设备密钥并重启管理端，待审原图仍可手审。回退应用时配套回退前后端，保留待审目录、草稿、建议及图库备份。旧版直发工具的行为与当前版本不同，恢复使用前先核查。
