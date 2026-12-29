-- Run as naiwa_migration after Alembic upgrade head (pg_0009).
-- No default grants on future tables. Review this file when changing the schema.
BEGIN;
GRANT SELECT (version_num) ON public.alembic_version TO naiwa_runtime;
GRANT SELECT ON public.memes, public.tags, public.series, public.meme_tags,
    public.similar_memes, public.avatars TO naiwa_runtime;
GRANT UPDATE (likes, updated_at) ON public.memes TO naiwa_runtime;
-- SELECT FOR UPDATE validates an active avatar. Grant one ordering column only.
GRANT UPDATE (sort_order) ON public.avatars TO naiwa_runtime;
GRANT SELECT, INSERT, DELETE, UPDATE (attempts, expires_at) ON public.auth_throttles TO naiwa_runtime;
GRANT SELECT, INSERT, DELETE ON public.sessions, public.user_likes TO naiwa_runtime;
GRANT SELECT (id, target_id, undone_at) ON public.meme_merges TO naiwa_runtime;
GRANT SELECT (merge_id, user_id), DELETE ON public.meme_merge_likes TO naiwa_runtime;
GRANT SELECT,
    INSERT (username, login_name, avatar_id, custom_avatar, password_hash, recovery_code_hash, last_login_at, deleted_at),
    UPDATE (username, login_name, avatar_id, custom_avatar, password_hash, recovery_code_hash, last_login_at, deleted_at, updated_at)
    ON public.users TO naiwa_runtime;
GRANT USAGE ON SEQUENCE public.users_id_seq TO naiwa_runtime;
COMMIT;
