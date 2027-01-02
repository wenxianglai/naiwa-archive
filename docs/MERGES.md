# Meme Merge 与 Undo · Phase 3.3.2 D

仅供真实 Local Admin 的 API 使用，地址为 `http://127.0.0.1:8765`。Demo 和公开 API 不提供这些操作。所有 POST 都需要 `X-Naiwa-Admin: 1` 和 JSON body。可直接在 [查重页面](http://127.0.0.1:8765/#/duplicates) 操作，步骤见 [Local Admin 指南](ADMIN.md#查重与合并)。查重模型只提供候选，人工确认或模型打分都不会自动合并。

## 升级与测试

旧图库先暂停服务，在项目根目录的 VS Code Terminal 逐条执行。备份成功后才继续 migration，确认 revision 为 `pg_0020` 再启动。

```sh
bun run db:backup
bun run db:migrate
bun run db:status
bun run dev:all
```

migration 把每张图的总赞减去账号点赞行数，差值存为 `legacy_likes`。负数会中断并回滚。存在合并历史时拒绝降级。回退整个 schema 请使用升级前的备份，撤销单次合并请用 Undo。

只想验证功能时从项目根目录运行以下测试。它创建独立 fixture、合成图片和测试账号，无须启动服务或加载模型。

```sh
cd backend
NAIWA_TEST_POSTGRES=0 ../.venv/bin/python -m pytest -q tests/test_merges.py
```

## 从 VS Code Terminal 预览

在另一个 Terminal 执行，先从列表找两个不同的在架 ID。下面只读，以 12 和 28 举例。换成真实编号后再使用。

```sh
base=http://127.0.0.1:8765
curl -sS "$base/library" | python3 -m json.tool --no-ensure-ascii
curl -sS "$base/merges/preview" -H 'X-Naiwa-Admin: 1' -H 'Content-Type: application/json' \
  -d '{"ids":[12,28]}' | python3 -m json.tool --no-ensure-ascii
```

| Method | Path | 用途 |
| --- | --- | --- |
| POST | `/merges/preview` 和 `/merges` | 手选两张图，预览和提交 |
| POST | `/duplicates/{candidate_id}/merge/preview` 和 `/duplicates/{candidate_id}/merge` | 只接受仍在列表、已 confirmed 且两张图内容未变的候选，无需 ids |
| GET | `/merges` 和 `/library/{item_id}/merges` | 全部历史或单张图历史，包括已撤销记录，按合并 ID 倒序。支持 limit 1–100 和 offset，默认 30、0 |
| GET | `/merges/{merge_id}` | 合并前后信息、原执行结果及已有的撤销结果 |
| POST | `/merges/{merge_id}/undo/preview` 和 `/merges/{merge_id}/undo` | 预览撤销和提交撤销 |

### 选择规则

- `target_id` 默认选较小的 ID，保留其收录时间和编号。若只有一张图有未撤销的合并，系统自动保留这张主图的编号，预览返回 `target_locked: true`。若两张图都有未撤销的合并，需先撤销其中一张的所有合并。另一张图的编号在合并后成为别名，撤销前不能再次参与合并。
- `media_id` 默认像素总数较大的图片，相同时优先 target。两个字段均可独立指定。即使保留旧编号，也可以展示新图。只调换数据库中的媒体引用，保留原图和预览文件。不要根据公开 ID 猜测文件路径。
- 名称和系列优先使用 target 的非空值，标签按 target、source 的顺序去重。两张图系列不同且都非空时，必须显式指定 `metadata.series`。只覆盖传入的字段，`null` 清空名称或系列，`[]` 清空标签。
- 例如 `{"ids":[12,28],"target_id":12,"media_id":28,"metadata":{"series":"课堂"}}`。从已确认候选进入时去掉 ids，使用默认选择时直接发送 `{}`。

### 提交

预览返回 `target`、`source`、`after`、`media_id`、账号去重数 `overlap`、账号总数 `registered`、`warnings`、`conflicts`、`can_merge` 和 `revision`。检查两张图及预计结果。存在冲突时调整输入重新预览。

**提交会修改真实图库。** 仅当 can_merge 为 true 且人工确认后，向对应的提交地址发送原预览 body，加上返回的 revision 和新的 operation_id。示意如下。

```json
{
  "ids": [12, 28],
  "revision": "替换成刚刚预览返回的完整值",
  "operation_id": "替换成一个新UUID"
}
```

成功返回合并记录的 `id`、两张图的 ID、候选 ID、操作时间、`after` 和 `overlap`。网络超时可原样重发，返回原执行结果。即使后来撤销过也不会再次合并。当前状态以历史记录的 `undone_at` 为准。新的动作使用新的 operation_id，建议用 `uuidgen`。更改任何选项都要重新预览。

## Likes 和 Undo

两张图的历史点赞相加，账号按 user ID 取并集，点过两张的账号只算一次，时间取较晚一次。例如 100 赞和 50 赞，其中分别有 10 和 5 个历史赞，20 个账号重复，合并后为 15 个历史赞和 115 个账号赞，共 130 赞。来源图暂时为 0。已点赞列表只显示主图。

| 合并后的行为 | Undo 的结果 |
| --- | --- |
| 未改变点赞，或重复 PUT 已点赞的主图 | 恢复原来点过的一张或两张图，保留各自的时间 |
| 取消点赞 | 不恢复任何一张，包括更早合并的记录 |
| 取消再点，或新用户点赞 | 只保留主图的新赞和时间 |
| 注销账号 | 清除该账号的点赞和可恢复记录 |

每张主图独立按后进先出顺序撤销，没有时间限制。先把 28 合入 12，再把 36 合入 12，就先撤销 36 那次。已下架的主图需先从回收站恢复。

1. 用合并记录 ID 请求 `POST /merges/{merge_id}/undo/preview`，body 为 `{}`。检查 `current`、预计恢复的 `target` 和 `source`、`conflicts` 和 `can_undo`。
2. 合并后追加的标签默认保留。其他改名、换图、系列修改或标签删改需要逐项指定。比如 `{"resolve":{"name":"current","media":"before"}}` 保留当前名称、恢复原图。以此重新预览。
3. 确认 can_undo 为 true 后，向对应的 undo 地址发送相同 body，另加本次预览 revision 和全新 operation_id。成功后两个原 ID 均可直接访问。合并和撤销都会让相关查重候选及旧相似推荐失效，可重新扫描。历史决定仍保留。
4. 若返回 409，检查冲突、文件完整性、复核状态、撤销顺序和最新点赞，重新预览。缺少管理 Header 或来源不符返回 403，未知合并记录返回 404，参数不合法返回 422。

历史 JSON 不含账号清单。恢复点赞需要的时间仅保存在独立的 `meme_merge_likes` 中，撤销时清除该层记录。合并、Undo、换图和导入使用同一把写锁，账号点赞与注销使用共享锁。预览不会写库。查询示例见 [queries.sql](queries.sql)，旧链接和点赞冲突处理见 [公开 API](API.md)。
