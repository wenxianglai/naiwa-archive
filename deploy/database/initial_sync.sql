-- 仅首次迁移或主动重建存储时执行。维护机须持有这批原图。
INSERT INTO naiwa_ops.publish (meme_id, digest)
SELECT id, sha256 FROM public.memes WHERE deleted_at IS NULL AND merged_into_id IS NULL
ON CONFLICT (meme_id) DO NOTHING;
