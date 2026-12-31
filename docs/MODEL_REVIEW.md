# 跑模型与人工审核

## 管理员怎么用

1. 在 **审核** 或 **图片 → 上传图片** 里加图。两页共用一份待审原图。上传完成后，所有管理员都能在 **审核** 和 **服务器** 旁边的 **跑模型** 看到它。上传不会自动发图给模型电脑。
2. 有模型的同事先按下方说明连接电脑，再打开 **跑模型**，勾选一页内要分析的图片，点 **开始运行并回传**。可以只选一张。程序逐张领取原图，推理后自动回传建议。勾选本身不会领取图片。
3. 所有管理员都能看进度和建议，按行内的 **审核** 可直接打开那张图。模型页约每 8 秒更新状态，其他人上传或处理图片后会更新队列。也可按 **刷新队列**。
4. 在 **审核** 页核对名称、合集和标签，按 **通过** 才发布。可以修改、清空或退回。设备离线、结果不确定、任务运行中或失败时，手审照常进行。失败后由操作员选择是否重跑。

云端不会自动通过或退回，也不会根据回传的判断预选退回原因或把图片放进“一起通过”组。有人先通过、退回或撤销上传，未交回的任务立即失效。重新送审也不能让旧任务生效。

### 表单里会填什么

| 字段 | 建议来源 |
| --- | --- |
| 判断 | `Checker.check` 的 `yes`、`no` 或 `unsure`，只供参考 |
| 标签 | `Tagger.tag` 的标签，保留顺序、去重，最多 32 个 |
| 合集 | `Collector.collect` 的 `title`，对应图库的 `series` |
| 图片名称 | 上游没有单图命名模型。判断为奶蛙且有标签时，用前两个标签组成“彩色 · 月亮”这样的候选名，超过 40 字只取第一个 |

手写内容、清单草稿和明确清空的值优先。未指定名称时依次采用来源标题、建议名称、可读文件名。编辑期间到达的新建议只更新提示，批量通过时如果预览依据有变化，需要重新确认。草稿沿用[后台的浏览器存储](ADMIN.md)，换设备不会同步草稿。共享的是模型建议和人工提交的结果。

## 给持有模型的同事

只在你控制的电脑上运行。程序会加载模型仓库的 Python 代码和权重，请先检查来源与[上游许可](https://github.com/JunWeiLi233/naiwa-yolo-model)。原图会从云端传到这台电脑，正常处理后临时文件会被清除。无需开放端口、数据库账号或云存储密钥。

### 首次准备

安装 [uv](https://docs.astral.sh/uv/getting-started/installation/) 和 [cloudflared](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/downloads/)。在本项目根目录执行。已有可信的模型目录时，直接把它传给 `--models`，跳过下面的克隆和检出步骤。

```sh
git clone https://github.com/JunWeiLi233/naiwa-yolo-model.git ../naiwa-yolo-model
git -C ../naiwa-yolo-model checkout --detach 14ef090607887ab416e930f0025b42ecd698d35f
uv run backend/scripts/model_worker.py --prepare --models ../naiwa-yolo-model
```

这里固定了本次核对接口的上游提交。确认 `model/` 下有完整的 `gallery.json`、`naiwa.pt`、`tags.pt` 和 `collections.pt`。首次准备会下载 Python 依赖和 SigLIP 2 缓存，需要网络和足够的磁盘空间，期间不连接管理端。正式运行时推理使用本机缓存。不要用旧的离线批处理命令 `ask_model.py` 代替工作程序，那条命令会移动部分图片。

### 每次连接

等管理端维护人完成下方配置。在同事自己的账号下用 Cloudflare Access 登录。用密码管理器向工作程序注入 `NAIWA_MODEL_WORKER_KEY`。以下 Bash 示例隐藏输入，结束时随子 shell 清除变量。

```bash
cloudflared access login -q https://admin.naiwa-archive.com
(
  read -r -s -p '设备密钥 ' NAIWA_MODEL_WORKER_KEY
  echo
  export NAIWA_MODEL_WORKER_KEY
  uv run backend/scripts/model_worker.py --models ../naiwa-yolo-model
)
```

看到“模型已就绪”后在管理页选图。按 `Ctrl+C` 可停止领取。Access 到期时重新登录并启动。没有设备密钥、登录账号不匹配或模型加载失败时，请先检查本机版本、准备步骤和管理员配置。不要把任何令牌、设备密钥或待审原图贴进日志、截图或问题报告。

## 给管理端维护人

- 将同一版本的管理端和 `npm run build:admin` 产物一起发布，保留现有 Access 验证和单进程配置。涉及 `backend/admin/access.py` 和 `deploy/` 的变更需要单独审核，遵循现有发布检查。旧页面直接调用 `POST /import` 会收到 409，刷新管理页后重新加入待审即可。本机工具的导入接口保留。
- 在云端管理服务的私密环境变量中填写 `NAIWA_MODEL_OPERATOR_EMAIL`，只填一位已列入 `NAIWA_ACCESS_EMAIL` 的管理员。用密码管理器生成 32 个随机字节，编码成 64 个小写十六进制字符，作为 `NAIWA_MODEL_WORKER_KEY`。只与这位同事的设备安全共享。不要写入 Git、前端变量或浏览器。
- 重新启动管理端。配置缺失或不匹配时，所有人仍可查看队列和手审，模型写入关闭。停用时移除设备密钥并重启。更换设备或密钥疑似泄露时，先停用，再生成新密钥并同步更换。
- 操作员身份取自已验证的 Access JWT。程序用 `cloudflared access token` 读取登录凭据，向固定的 HTTPS 管理域名发送请求，不跟随重定向。设备权限由这个账号和独立密钥共同验证，在线状态表示该程序最近有联系，无法证明物理设备身份。只在加载成功后开始轮询。
- 等待、执行、失败和在线状态在一个管理进程内维护。重启会清空这些状态并使旧任务失效，需要重新勾选。成功建议按原图摘要原子写入 `inbox/.model-review/<digest>.json`，重跑失败仍保留上次成功的建议。只为待审图展示，重新送审同一内容可再次看到旧建议。建议不写入图库、旧 `.model.jsonl` 或训练集。

## 管理端接口

这些路由只在管理端提供。写请求继续校验来源和 `X-Naiwa-Admin: 1`。设备请求还要带操作员的 Access 登录凭据和 `X-Naiwa-Model-Key`。浏览器不持有设备密钥。

| 方法和路径 | 权限与行为 |
| --- | --- |
| `GET /inbox` | 管理员读取待审列表。可选的 `suggestion` 是建议，`inbox_revision` 用于发现队列变化 |
| `GET /model-review` | 管理员读取自己的 `operator` 权限、`connected`、`inbox_revision`、按摘要索引的 `jobs` 和 `results` |
| `POST /model-review/start` | 设备在线时由指定管理员提交 `{"digests":[…]}`。每批 1–32 张，最多 128 个活动任务，重复的活动任务不再入队 |
| `POST /model-review/claim` | 设备领取下一张，空闲返回 204。有任务返回 JPEG 或 PNG 字节和 `X-Naiwa-Digest`、`X-Naiwa-Lease`。单张最多 32 MiB，领取后再核对 SHA-256 |
| `POST /model-review/heartbeat` | 设备在慢推理期间保持在线。返回 204，不领取图片或延长任务期限 |
| `POST /model-review/result` | 设备提交 `digest`、一次性 `lease` 和 `suggestion`。成功返回 204。建议包含 `answer`、`tag`、`series`、`name` 和 12 位模型版本摘要 `version`。失败提交 `suggestion: null` |

空闲时设备每 5 秒查询一次，慢推理期间每 12 秒报告在线。30 秒无联系停止接受新任务，断联 5 分钟后排队任务转为失败。已领取任务限时 5 分钟，程序为推理预留 4 分钟。权限不足返回 403，设备离线、图片已处理或旧任务回传返回 409，超大图片返回 413，队列满返回 429。

**后续用户投稿** 可以在完成投稿权限、内容校验和隔离处理后，把合规原图交给同一待审入口。模型程序始终只从管理端领取待审字节，不接收用户提供的文件路径或下载地址。本次没有开放公众投稿或模型接口。
