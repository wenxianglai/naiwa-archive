# 探索页如何分开相似图片

[探索页](../frontend/src/pages/ExplorePage.tsx) 在没有搜索词时启用[相似图排布](../frontend/src/components/pictureWallSpacing.ts)。浏览器在新一页显示前，按实际列宽试排，尽量让相似图之间隔着一张别的图。保留每一张图、接口的分页边界和游标。搜索结果沿用接口顺序。

## 为什么要看图片的位置

瀑布流中，一张长图可能挨着另一列的几张短图。只检查列表前后两项会漏掉这些邻居。换成两列时，同一批图片的邻居也会改变。

复用 [arrangeWall](../frontend/src/components/pictureWallLayout.ts) 得到每张图的列号、顶部和高度。按以下规则统计相似且相邻的图片对，每对只计一次。

- **上下**。同列中连续的两张图。扫描到下一张时检查上一张，正常的卡片间距不影响判断。
- **左右**。列号相差 1，且 `max(topA, topB) < min(bottomA, bottomB)`。检查所有重叠的卡片。一张长图可以同时挨着几张短图。
- 只在角上相接、隔列或同列中间另有卡片的两张图都不算相邻。

## 如何判断两张图相似

用图片编号对表示相似关系。只要一方把另一方列为相似图，就检查这对图片。不要传递推断，甲像乙、乙像丙，不代表甲像丙。

[生成脚本](../backend/scripts/explore_neighbors.py) 只读查询 PostgreSQL 中的在架图片，按文件摘要和模型版本匹配 `inbox/.similar.db` 中的主题向量。两个单位向量的点积达到 0.60 就保留这对编号，包括近乎相同的副本。详情页的推荐名次和条数不影响排布。

用 `bun run dev:real` 启动真实图库时，如果有本地缓存和同级目录 `naiwa-yolo-model` 的模型文件，会自动更新 `frontend/src/data/explore-neighbors.generated.json`。生成需要运行后端的 Python 环境装有 NumPy。编号表只用于当前图库，不提交。新增、替换或下架图片后，先更新特征缓存，再重启开发服务或在项目根目录执行以下命令并刷新页面。打包网站前也要为目标图库生成一次。

```powershell
Set-Location backend
uv run --python 3.11 --with-requirements requirements.txt --with numpy python -m scripts.explore_neighbors
```

[浏览器](../frontend/src/data/exploreNeighbors.ts) 只按需加载编号表，手机无需运行模型。生成失败时会保留上一次的文件，缺少特征的图片没有相似约束。没有编号表或加载失败时，图片按接口顺序显示。示例图库和 Mock 跳过这一步。

## 怎样换位

调用 `spacePage(previous, page, columns, alignBottom)`。前两项分别是已显示的图片和本页原始列表。每张图除了编号和尺寸，还有相似编号集合 `near`。函数只返回本页的新顺序。接口列表和点赞状态继续按原编号保存。

1. 按已显示的顺序还原每列末尾的图片和下一张图的落点。前页不参与换位。
2. 找到最短列。按原序尝试尚未放置的图片，排除与上方图片相似的候选图。左右列末尾的图片如果越过落点，也排除与它们相似的候选图。落点只会下移，所以更早的侧边图片不会与新图重叠。
3. 如果没有候选图，撤回上一步，试下一种选择。先把每张图的位移限制在 3 位内。搜索受阻时，优先放置在本页有更多相似图的卡片，再逐步放宽位移，最多在本页内重排。
4. 在末页调用 `arrangeWall` 拉平底部，按最终矩形复查，包括高度发生变化的前页图片。仍有冲突就继续回溯。
5. 每次尝试最多搜索 1200 个状态，末页最多复核 8 个完整布局。常规尝试失败后再按固定种子尝试 32 种候选顺序。搜索用尽或本页无解时保留原序，不隐藏图片。全库实测达到零冲突不代表任意一批图片都有解。

[PictureWall](../frontend/src/components/PictureWall.tsx) 调用 `spaceWall`，让渲染、键盘焦点和位置缓存共用显示顺序。每 40 张为一页，追加时保留排好的整页。从详情页返回时，即使一次恢复多页，也按相同边界试排。列数、列宽或间距变化后按分页顺序重算。点赞、图片解码和滚动不触发换位。

## 如何验证

在 `frontend/` 运行 `node --test tests/picture-wall*.test.mjs tests/thumbnail-proxy.test.mjs`。在装有 NumPy 的后端测试环境中运行 `python -m pytest -q tests/test_explore_neighbors.py`，核对下架、合并、换图和模型版本变化后的导出结果。

用浏览器打开无搜索词的 `/explore`。每次加载下一页时，核对已显示图片顺序和新一页的编号集合。到达末页后，按每张卡片的实际矩形复查相似对。检查缩略图时要回滚到浏览器跳过的图片，确认每张图都加载成功。开发和预览服务的 API 代理复用到后端的连接，避免快速滚动时耗尽本地端口。
