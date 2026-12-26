# 奶蛙档案馆 · Local Admin Tool

从 **VS Code → File → Open Folder…** 打开项目根目录（含 `.vscode`、`backend`、`docs` 的「奶蛙」文件夹）。使用 Python 3.11 virtual environment，先按 [PostgreSQL 指南](POSTGRES.md) 初始化本机 database。

![待导入页面，截图使用 Mock Data](admin-preview.png)

## 1. 启动与停止

1. 按 `⇧⌘P`，输入 `Tasks: Run Task`。
2. 选择 **Naiwa: Local Admin**。浏览器会打开 [本地管理页面](http://127.0.0.1:8765/)。若没有自动打开，点击链接即可。
3. 使用期间保持 VS Code 里的 task 运行。结束时在对应的 Integrated Terminal 按 `Ctrl+C`，或运行 `Tasks: Terminate Task`。

启动需要本机 PostgreSQL 在线。没有修改公开网站的 API contract。管理工具与图库 API 是两个独立进程，分别使用 8765、8000 端口。只在自己的电脑使用，不要做 port forwarding 或对外部署。

若想用 VS Code → Terminal → New Terminal 启动，以下命令从项目根目录执行，效果与 task 相同。两种方式选一种即可。

```sh
cd backend
../.venv/bin/python -m admin --open
```

端口被占用时先检查 8765 是否已有 Local Admin 在运行。切换浏览器、主机名或端口会切换草稿所在的 localStorage，请先导出 manifest。

## 2. 给新图设置 name、tag 和 series

1. 在「待导入」选择文件夹，或选中多张图片，也可以拖放图片文件。浏览器可能显示“上传”确认。所选图片由浏览器发送给本机的 127.0.0.1，工具不向外部服务传送图片。建议把准备好的图片放入单独的文件夹。
2. 只处理文件夹第一层，跳过隐藏项和子目录。支持静态 JPEG、PNG，按实际文件内容检查。同层 `manifest.json` 可选，格式与 [Batch Import CLI](IMPORT.md) 相同。已保存的本机草稿优先于 manifest。检查失败时请先确认文件名和 JSON。
3. 左侧可按文件名、名称、标签、系列搜索，或选「未标注」「重复」「有问题」等状态。中间点击图片查看原图，按 Esc 关闭。右侧的「图片名称」允许重复，去首尾空白后最多 40 个字符。留空保存为 null，导出 manifest 时仍按文件名匹配。输入一个 tag 后按 Enter 或点击加号，点击常用标签可切换，点击已选标签的 × 可移除。series 最多一个，可新建、选已有系列，或清空为 null。单项限 1–40 个字符。
4. 右侧「加入本次导入」默认勾选可入库的图。取消勾选即可跳过该图。文件完全相同的图片自动跳过，同批只处理第一张。库内重复图可直接跳转到对应的档案修改。
5. 新图的标注与勾选状态自动存入当前浏览器 localStorage，按文件内容的 SHA-256 匹配。刷新后需要重新选择文件，浏览器不会替你重新打开原目录。标签输入框中尚未按 Enter 的字不会自动写入草稿。重要批次建议点「导出 manifest」另存一份。
6. 「批量入库」会列出导入数量、未标注数量和实际 storage 位置。**入库按整批勾选状态执行，搜索或筛选不会缩小导入范围。** 确认后按文件名自然排序逐张入库。未设置标注的图使用空标签和空系列。失败时已成功的记录仍会保留，修复问题后可重试。

导出的是 JSON 标注，不含原图。包括本批勾选的可导入图片和本批成功入库的图片，不含跳过或重复图片。注意 CLI 会独立扫描目录中的所有文件，若要用 CLI 导入其中一部分，请将目标图片和对应 manifest 单独放在一个目录。

## 3. 修改已入库图片

点击「已入库」，用编号、name、tag 或 series 搜索，选择需要的图片。修改后点击「保存修改」或按 `⌘S`。不想保留时点击「撤销修改」。未保存就切换图片时会提示确认。另一个窗口已改过同一张图时，保存会提示冲突。记下当前改动、刷新图库后再编辑。

可修改 `name`、`tag` 与 `series`。ID、likes、原图和 thumbnail 不会改动。已入库图片的保存直接写入 PostgreSQL，不会回写最初的 manifest。重新导入相同文件不会覆盖馆藏标注。真实 API 在下一次请求读取新 metadata。Mock API 独立使用临时样例。

| 快捷键 | 作用 |
| --- | --- |
| Enter | 在标签框添加一个 tag |
| Esc | 离开输入框或关闭预览 |
| ← / → | 焦点在输入框外时切换上一张、下一张 |
| ⌘S / Ctrl+S | 已入库时保存修改，待导入时仅保留草稿 |

## 4. 数据位置与维护

图片默认在项目的 `storage/postgres/` 下，原图、两种预览分别在 `original/`、`320/` 和 `640/`。点击右上角的问号查看实际目录。运行 `Naiwa: Database Status` 确认连接和数量。旧版 `storage/original/` 的文件不会自动入库。备份、恢复和排错见 [PostgreSQL 指南](POSTGRES.md)。

## 5. Phase 3.1 批量整理

初次升级请先停止旧的 Admin 和 API，备份后运行 **Naiwa: Migrate Database**，再启动两个 task 并刷新浏览器。新版本仍只使用本机 8765。外部网站及 Railway 部署不要公开 Admin。

![批量整理和多选，使用 Mock 图片](admin-batch.png)

**整理一批未分类的图**

1. 待导入时可直接入库，未填写的 tag 为 `[]`，series 为 `null`。
2. 点击顶部「批量整理」。筛选「无标签」会找到标签为空的图片，即使已经有系列。支持关键词、系列和标签组合筛选。选择「无系列」可以补齐系列。
3. 点击卡片勾选，按住 Shift 选择连续范围，⌘A / Ctrl+A 全选当前筛选结果，Esc 取消，按 / 进入搜索框。切换筛选会清空选择。
4. 在右侧填写要添加或移除的标签。多个用中英文逗号分隔。原有的其他标签保留。系列可选保持、统一设置或移除。检查确认框中的数量再应用。有并发改动时整批取消，请刷新并核对。
5. 单选可跳转到逐张编辑，或替换原图。替换保留 ID、名称、收录时间、标签、系列和点赞，按新尺寸重新生成预览。旧文件仍在磁盘上。新文件使用带版本号的文件名，网站仍使用同一个图片 API。
6. 「移入回收站」隐藏选中的图片。切换图库筛选至「回收站」，勾选后点「恢复所选图片」。文件与点赞关系保留。不提供永久删除。
7. 无选择时导出当前筛选结果，有选择时只导出选中项目。得到的 manifest.json 以现有原图文件名为 key，包含 name、tag 和 series。要重新导入，请把对应的原图和 manifest 复制到图库外的空目录，不要把整个存储目录当作待导入文件夹。

**标签与系列** 支持新建、重命名和删除未使用项。改名对已入库及回收站内的档案生效，浏览器内待导入的草稿不会自动更名。清单数量包括回收站。**官方头像** 可新增静态图片，自动裁切至 256 × 256 PNG，支持启用与停用。账号 API 只列出启用中的头像，参见 [User System](ACCOUNTS.md)。

<a id="backup"></a>
## 6. 备份与隔离恢复

使用项目专用本地 PostgreSQL。先暂停写入，在 VS Code 运行 **Naiwa: Backup Archive**。成功后复制整个输出目录到另一块磁盘。包括 public schema 的 archive.dump、media 目录和 checksums.json。备份含非公开数据，不要提交到 Git。媒体包括被替换的旧版本。校验用于检测文件变化，不证明来源可信。

仅恢复自己创建的可信备份。先在 pgAdmin 用管理员连接创建独立空 database，例如 `naiwa_restore_check`，Owner 选 `naiwa_app`。在项目根目录新开 VS Code Terminal，将示例路径替换为实际输出目录。

```sh
cd backend
backup="../storage/backups/pg-实际时间戳"
../.venv/bin/python -m scripts.backup verify "$backup"
../.venv/bin/python -m scripts.backup restore "$backup" naiwa_restore_check
```

恢复只接受独立的本机 `naiwa_restore_*` 空库和未使用的 `storage/同名目录`，不改当前 .env。若失败，请保留输出用于检查，换一个空目标再试。可在 pgAdmin 检查恢复库，也可在 backend 目录临时核对配置。

```sh
NAIWA_DB_NAME=naiwa_restore_check NAIWA_STORAGE=storage/naiwa_restore_check ../.venv/bin/python -m scripts.db_status
```

若决定切换图库，停止服务后将根目录 .env 中 NAIWA_DB_NAME 和 NAIWA_STORAGE 同时指向验证过的恢复库和媒体目录，再运行 migration 并重启。请保留旧库直到验证完成。
