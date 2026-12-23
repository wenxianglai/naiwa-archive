# 奶蛙档案馆 · Local Admin Tool

从 **VS Code → File → Open Folder…** 打开项目根目录（含 `.vscode`、`backend`、`docs` 的「奶蛙」文件夹）。当前 Mac 上已经有 Python 3.11 virtual environment 和 SQLite database。

![待导入页面，截图使用 Mock Data](admin-preview.png)

## 1. 启动与停止

1. 按 `⇧⌘P`，输入 `Tasks: Run Task`。
2. 选择 **Naiwa: Local Admin**。浏览器会打开 [本地管理页面](http://127.0.0.1:8765/)。若没有自动打开，点击链接即可。
3. 使用期间保持 VS Code 里的 task 运行。结束时在对应的 Integrated Terminal 按 `Ctrl+C`，或运行 `Tasks: Terminate Task`。

启动不依赖 npm、VS Code extension 或第三方服务。没有修改公开网站的 API contract。管理工具与图库 API 是两个独立进程，分别使用 8765、8000 端口。只在自己的电脑使用，不要做 port forwarding 或对外部署。

若想用 VS Code → Terminal → New Terminal 启动，以下命令从项目根目录执行，效果与 task 相同。两种方式选一种即可。

```sh
cd backend
../.venv/bin/python -m admin --open
```

端口被占用时可以加 `--port 8766`。切换浏览器、主机名或端口会切换草稿所在的 localStorage，请先导出 manifest。

## 2. 给新图设置 tag 和 series

1. 在「待导入」选择文件夹，或选中多张图片，也可以拖放图片文件。浏览器可能显示“上传”确认。所选图片由浏览器发送给本机的 127.0.0.1，工具不向外部服务传送图片。建议把准备好的图片放入单独的文件夹。
2. 只处理文件夹第一层，跳过隐藏项和子目录。支持静态 JPEG、PNG，按实际文件内容检查。同层 `manifest.json` 可选，格式与 [Batch Import CLI](IMPORT.md) 相同。已保存的本机草稿优先于 manifest。检查失败时请先确认文件名和 JSON。
3. 左侧可按文件名、标签、系列搜索，或选「未标注」「重复」「有问题」等状态。中间点击图片查看原图，按 Esc 关闭。右侧输入一个 tag 后按 Enter 或点击加号，点击常用标签可切换，点击已选标签的 × 可移除。series 最多一个，可新建、选已有系列，或清空为 null。单项限 1–40 个字符。
4. 右侧「加入本次导入」默认勾选可入库的图。取消勾选即可跳过该图。文件完全相同的图片自动跳过，同批只处理第一张。库内重复图可直接跳转到对应的档案修改。
5. 新图的标注与勾选状态自动存入当前浏览器 localStorage，按文件内容的 SHA-256 匹配。刷新后需要重新选择文件，浏览器不会替你重新打开原目录。标签输入框中尚未按 Enter 的字不会自动写入草稿。重要批次建议点「导出 manifest」另存一份。
6. 「批量入库」会列出导入数量、未标注数量和实际 storage 位置。**入库按整批勾选状态执行，搜索或筛选不会缩小导入范围。** 确认后按文件名自然排序逐张入库。未设置标注的图使用空标签和空系列。失败时已成功的记录仍会保留，修复问题后可重试。

导出的是 JSON 标注，不含原图。包括本批勾选的可导入图片和本批成功入库的图片，不含跳过或重复图片。注意 CLI 会独立扫描目录中的所有文件，若要用 CLI 导入其中一部分，请将目标图片和对应 manifest 单独放在一个目录。

## 3. 修改已入库图片

点击「已入库」，用编号、tag 或 series 搜索，选择需要的图片。修改后点击「保存修改」或按 `⌘S`。不想保留时点击「撤销修改」。未保存就切换图片时会提示确认。另一个窗口已改过同一张图时，保存会提示冲突。记下当前改动、刷新图库后再编辑。

只允许修改 `tag` 与 `series`。ID、likes、原图和 thumbnail 不会改动。已入库图片的保存直接写入 SQLite，不会回写最初的 manifest。重新导入相同文件不会覆盖馆藏标注。真实 API 在下一次请求读取新 metadata。Mock API 独立使用临时样例。

| 快捷键 | 作用 |
| --- | --- |
| Enter | 在标签框添加一个 tag |
| Esc | 离开输入框或关闭预览 |
| ← / → | 焦点在输入框外时切换上一张、下一张 |
| ⌘S / Ctrl+S | 已入库时保存修改，待导入时仅保留草稿 |

## 4. 数据位置与维护

默认使用项目的 `storage/archive.sqlite3`、`storage/original/`、`storage/320/` 和 `storage/640/`。点击右上角的问号可以查看实际目录。备份请先停止写入，再复制完整的 storage 目录。若想试用独立空库，可在 VS Code Integrated Terminal 运行下面的命令，使用不同端口，结束后 Ctrl+C。

```sh
(
  export NAIWA_STORAGE="$(mktemp -d)"
  echo "$NAIWA_STORAGE"
  cd backend
  ../.venv/bin/python -m alembic upgrade head
  ../.venv/bin/python -m admin --port 8766 --open
)
```

新环境需要先按 [README](../README.md) 安装依赖。然后用 `Tasks: Run Task → Naiwa: Migrate Database` 初始化 database，再运行 Local Admin。若要运行 `Naiwa: Run Tests`，先在根目录的 Integrated Terminal 里运行 `.venv/bin/python -m pip install -r backend/requirements-dev.txt`。Tests 使用独立临时目录。
