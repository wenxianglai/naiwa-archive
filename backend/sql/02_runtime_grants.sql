-- 升级到 pg_0020 后，由 naiwa_migration 执行。
-- No default grants on future tables. Review this file when changing the schema.
BEGIN;
GRANT SELECT (version_num) ON public.alembic_version TO naiwa_runtime;
GRANT SELECT ON public.memes, public.tags, public.series, public.meme_tags,
    public.similar_memes, public.avatars TO naiwa_runtime;
GRANT UPDATE (likes, updated_at, contributor_id) ON public.memes TO naiwa_runtime;
-- SELECT FOR UPDATE validates an active avatar. Grant one ordering column only.
GRANT UPDATE (sort_order) ON public.avatars TO naiwa_runtime;
GRANT SELECT, INSERT, DELETE, UPDATE (attempts, expires_at) ON public.auth_throttles TO naiwa_runtime;
GRANT SELECT, INSERT, DELETE ON public.sessions, public.user_likes TO naiwa_runtime;
-- 投稿查重需要对照原始文件摘要和未撤销合并保留的图片。
GRANT SELECT (sha256, meme_id) ON public.restore_sources TO naiwa_runtime;
GRANT SELECT (id, target_id, undone_at, snapshot) ON public.meme_merges TO naiwa_runtime;
GRANT SELECT (merge_id, user_id), DELETE ON public.meme_merge_likes TO naiwa_runtime;
GRANT SELECT,
    INSERT (username, login_name, avatar_id, custom_avatar, password_hash, recovery_code_hash, last_login_at, deleted_at),
    UPDATE (restrictions, username, login_name, avatar_id, custom_avatar, bio, profile_public, likes_public,
            password_hash, recovery_code_hash, last_login_at, deleted_at, updated_at)
    ON public.users TO naiwa_runtime;
-- 允许本人提交和注销清理，审核结果由管理端更新。公开接口只读取投稿缩略图。
GRANT SELECT, INSERT, DELETE ON public.comments TO naiwa_runtime;
GRANT SELECT, INSERT, DELETE, UPDATE (choice) ON public.comment_votes TO naiwa_runtime;
GRANT SELECT, INSERT, DELETE, UPDATE (read_at) ON public.notifications TO naiwa_runtime;
GRANT SELECT (id, user_id, status, activity_hidden, source_digest, digest, thumbnail, width, height,
              meme_id, reason, reviewed_at, created_at),
    INSERT, DELETE ON public.submissions TO naiwa_runtime;
GRANT USAGE ON SEQUENCE public.users_id_seq, public.comments_id_seq,
    public.notifications_id_seq, public.submissions_id_seq TO naiwa_runtime;
COMMIT;
