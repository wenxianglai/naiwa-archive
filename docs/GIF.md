# GIF 媒体约定 · Phase 5.2A

GIF 仅用于管理员导入与人工审核，沿用 memes 的 ID、NW 编号和可见性。公开投稿、头像、爬虫和模型设备保留原有入口规则。GIF 只做原始字节的 SHA-256 精确查重，不送入相似度、自动修复、去水印或模型建议流程。

## 读取约定

以编号 3001、200×200 合成样本为例，省略版本后缀，D 为原件 SHA-256。Local 按数据库的媒体 owner 及版本读文件。R2 由 API 验证可见性后提供私有对象键，Worker 再查缓存或读取对象。

| 格式 | size | 本地 | R2 | MIME |
|---|---|---|---|---|
| JPEG | original / 320 / 640 | original/3001.jpg | archive/D/original.jpg | image/jpeg |
| PNG | original / 320 / 640 | original/3001.png | archive/D/original.png | image/png |
| GIF | original | original/3001.gif | archive/D/original.gif | image/gif |
| GIF | 320 | 320/3001.png | archive/D/320.png | image/png |
| GIF | 640 | 640/3001.png | archive/D/640.png | image/png |

静态图仅当长边超出请求尺寸时才单独生成预览，同后缀。GIF 必须有两份首帧静态 PNG，长边等比缩小、不放大。缺失封面时禁止回退为动图。下载原件用 `GET /api/v1/memes/3001/image?download=true`。

## 共享接口

- 媒体内核使用 `app.services.media.DecodedImage`（extension、image、frame_count、duration_ms）。`app.services.gif.decode_gif(raw)` 验证所有帧并交付首帧，调用方关闭 image。图库通过 `ingest.decode_archive(raw)` 分流，原 `ingest.decode` 保持仅静态。`ingest.prepare` 仍返回记录和按 size 存放的 bytes。
- `ArchiveItem.media_file(size)` 调用 `resolve_media` 决定实际 size、extension、mime，`media_key` 与 `r2_key` 使用同一结果。文件名不得靠调用方猜测。
- `pg_0020` 增加帧数和单轮声明时长。静态图片默认 1 帧、时长 null。GIF 延时缺失或为零按 0 计，不乘循环次数，也不代表浏览器实播时长。单帧 GIF 仍按格式筛选，animated 为 false。
- `GET /api/v1/memes?media_type=gif` 可改用 `static`，省略时包含两者。媒体字段示例如下，旧响应缺失时客户端按静态处理。分类保留 covers 编号，用可选的 gif_ids 标明其中的 GIF。待审图片沿用 digest 与 thumbnail 入口，增加 media_type 标识。

```json
{"media_type":"gif","animated":true,"frame_count":2,"duration_ms":160}
```

测试共用 `tests.gif_samples.gif_bytes()`，默认 200×200、透明、两帧，每帧 80 ms。
