# C4.2 · 已上架图片的加密交接

`scripts.migration_transfer` 只处理文件。它不会连接网络或数据库，不修改 Gallery，不运行 Apply。上传和正式入库需要分别授权。

## 本地准备

用 [C1](MIGRATION_PACKAGE.md) 的 `--ids` 分批导出。每批只放已核对的上架图片，排除 Inbox、草稿和需要复核的历史版本。独立核对每个 ZIP 的 SHA-256。不要从接收端的文件名反推可信摘要。

在 VS Code 的 POSIX Terminal 中使用项目开发环境。下例从仓库根目录进入 backend，要求三个路径都是绝对路径。为每次交接使用新目录。

```sh
cd backend
umask 077
mkdir -m 700 "$SEALED" "$KEYS" "$CHECK"
../.venv/bin/python -m scripts.migration_transfer seal "$ZIP" --sha256 "$EXPECTED" --output "$SEALED" --keys "$KEYS"
../.venv/bin/python -m scripts.migration_transfer open "$SEALED/naiwa-migration-$EXPECTED.fernet" --sha256 "$EXPECTED" --output "$CHECK" < "$KEYS/naiwa-migration-$EXPECTED.key"
```

- `SEALED` 仅放密文。把 `KEYS` 放在代码库和同步盘之外，和密文目录分开。不要在命令参数、环境变量或日志中放密钥内容。每批使用独立密钥。保留原 ZIP 和密钥直到验收结束。
- `CHECK` 是独立的私有接收目录。接收端从标准输入读取密钥，先认证密文，再比对 ZIP 摘要并验证 C1 清单。只在全部通过后发布文件。不会覆盖已有文件。失败后先确认已生成的文件，使用新的空目录重试。
- [Fernet](https://cryptography.io/en/latest/fernet/) 在内存中处理完整消息。此工具把单批 ZIP 限制为 24 MiB。更大的包请按 ID 拆分。要求 POSIX、硬链接、目录权限 0700、密钥及输出文件权限 0600。

## Railway 暂存

先用 Railway CLI 核对项目、环境、服务和部署，再按 [Railway SSH](https://docs.railway.com/cli/ssh) 在已核对的挂载卷上建立私有临时目录。选择 Gallery、Inbox 和备份路径之外的位置。通过 SFTP 仅上传逐个指定的密文。比对每个远端文件和本地输出的 `encryptedSha256`，确认权限和文件数。此时密钥仍留在本机，数据库与公开可见性均不变。

## 构建版本核对

Release Service 对经过验证的 Git checkout 打包后将 40 位 commit 写入 Admin 镜像的 `/srv/backend/deploy/release-commit.txt`。文件由 root 所有，权限 0444。未改变服务内容的提交不触发额外部署，所以应与实际发布 Admin 的 commit 比较。平台同时提供 `RAILWAY_GIT_COMMIT_SHA` 时两者必须一致。两者都缺少或与独立确认的目标不符时停止。不要在运行中的容器手工补写版本，也不要关闭 Release Service 的部署文件审查。

后续解密和 [Preflight](MIGRATION_PREFLIGHT.md) 均在已批准的维护窗口内进行。只在确认完整 Restore 证据、预览及 Rollback 方案之后考虑正式导入。现有 Apply 和 Rollback 仍仅用于 sandbox。
