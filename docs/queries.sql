-- 奶蛙档案馆 · PostgreSQL 练习。全部只读，可在 pgAdmin Query Tool 逐段选中运行。
-- 1. 确认连接，预期 naiwa_archive / naiwa_app / public。
SELECT current_database(), current_user, current_schema(), version();
SELECT version_num FROM public.alembic_version;

-- 2. 新图库是 0。即使图片文件在磁盘，未入库也不会出现在这里。
SELECT count(*) AS total FROM public.memes WHERE deleted_at IS NULL AND merged_into_id IS NULL;

-- 3. 看最近入库的 20 张。可以把 DESC 改成 ASC，从第一张开始。
SELECT id, name, extension, width, height, file_size, likes, created_at
FROM public.memes
WHERE deleted_at IS NULL AND merged_into_id IS NULL
ORDER BY id DESC LIMIT 20;

-- 4. 合并四张表，得到 API 中的一张图一行。没有 tag 或 series 的图也保留。
SELECT m.id, m.name, m.width, m.height, m.created_at,
       COALESCE(array_agg(t.name ORDER BY mt.position)
                FILTER (WHERE t.id IS NOT NULL), '{}') AS tag,
       s.name AS series, m.likes
FROM public.memes AS m
LEFT JOIN public.series AS s ON s.id = m.series_id
LEFT JOIN public.meme_tags AS mt ON mt.meme_id = m.id
LEFT JOIN public.tags AS t ON t.id = mt.tag_id
WHERE m.deleted_at IS NULL AND m.merged_into_id IS NULL
GROUP BY m.id, s.name
ORDER BY m.id DESC LIMIT 50;

-- 5. 找出没有任何标签的图片。NOT EXISTS 检查是否缺少对应的关联行。
SELECT m.id FROM public.memes AS m
WHERE m.deleted_at IS NULL AND m.merged_into_id IS NULL AND NOT EXISTS (
  SELECT 1 FROM public.meme_tags AS mt WHERE mt.meme_id = m.id
)
ORDER BY m.id;

-- 6. 热门标签。把标签按关联图片数量排序。
SELECT t.name, count(*) AS total
FROM public.tags AS t
JOIN public.meme_tags AS mt ON mt.tag_id = t.id
JOIN public.memes AS m ON m.id = mt.meme_id
WHERE m.deleted_at IS NULL AND m.merged_into_id IS NULL
GROUP BY t.name ORDER BY total DESC, t.name COLLATE "C";

-- 7. 找出同时有「经典」和「艺术」标签的图。
SELECT mt.meme_id
FROM public.meme_tags AS mt
JOIN public.tags AS t ON t.id = mt.tag_id
JOIN public.memes AS m ON m.id = mt.meme_id
WHERE m.deleted_at IS NULL AND m.merged_into_id IS NULL AND t.name IN ('经典', '艺术')
GROUP BY mt.meme_id HAVING count(*) = 2
ORDER BY mt.meme_id DESC;

-- 8. 排行榜，同赞数按新收录优先。
SELECT id, likes FROM public.memes
WHERE deleted_at IS NULL AND merged_into_id IS NULL ORDER BY likes DESC, id DESC LIMIT 10;

-- 9. Phase 3.3.1 已点赞列表。把 l.user_id = 1 中的 1 换成要核对的 User ID。
SELECT l.user_id, l.meme_id, m.name, m.width, m.height, m.created_at,
       ARRAY(
           SELECT t.name
           FROM public.meme_tags mt
           JOIN public.tags t ON t.id = mt.tag_id
           WHERE mt.meme_id = m.id
           ORDER BY mt.position
       ) AS tag,
       s.name AS series, m.likes, l.created_at AS liked_at
FROM public.user_likes l
JOIN public.memes m ON m.id = l.meme_id
LEFT JOIN public.series s ON s.id = m.series_id
WHERE l.user_id = 1 AND m.deleted_at IS NULL AND m.merged_into_id IS NULL
ORDER BY l.created_at DESC, l.meme_id DESC;

-- 核对所有图片的点赞总数。正常情况下没有结果。
SELECT m.id, m.likes, m.legacy_likes, count(l.user_id) AS registered
FROM public.memes m LEFT JOIN public.user_likes l ON m.id = l.meme_id
GROUP BY m.id
HAVING m.likes <> m.legacy_likes + count(l.user_id);

-- 查阅最近 20 次合并。undone_at 为空表示尚未撤销。
SELECT id, target_id, source_id, candidate_id, created_at, undone_at
FROM public.meme_merges ORDER BY id DESC LIMIT 20;
