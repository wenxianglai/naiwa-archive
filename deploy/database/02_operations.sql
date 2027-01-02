-- 仅对 01_roles.sql 创建的独立项目运行。先由 naiwa_migrate 建表，再由 postgres 执行本文件。
BEGIN;
SET LOCAL search_path = public;
DO $$
BEGIN
    IF (SELECT version_num FROM public.alembic_version) IS DISTINCT FROM 'pg_0020'
       OR (SELECT count(*) FROM pg_tables WHERE schemaname='public') <> 21
       OR EXISTS (SELECT FROM pg_tables WHERE schemaname='public' AND tableowner <> 'naiwa_migrate') THEN
        RAISE EXCEPTION '数据库版本、表数量或所有者与初始部署不符';
    END IF;
END $$;

CREATE SCHEMA naiwa_ops;
REVOKE ALL ON SCHEMA naiwa_ops FROM PUBLIC, anon, authenticated, service_role;
CREATE TABLE IF NOT EXISTS naiwa_ops.revision (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    version uuid NOT NULL DEFAULT gen_random_uuid()
);
INSERT INTO naiwa_ops.revision DEFAULT VALUES ON CONFLICT (singleton) DO UPDATE SET version = gen_random_uuid();
GRANT USAGE ON SCHEMA naiwa_ops TO naiwa_api;
GRANT SELECT ON naiwa_ops.revision TO naiwa_api;
CREATE OR REPLACE FUNCTION naiwa_ops.invalidate() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    UPDATE naiwa_ops.revision SET version = gen_random_uuid();
    RETURN NULL;
END $$;
REVOKE ALL ON FUNCTION naiwa_ops.invalidate() FROM PUBLIC;

-- 发布任务和收录同事务提交。替换时覆盖旧任务，下架时撤销任务。
CREATE TABLE IF NOT EXISTS naiwa_ops.publish (
    meme_id bigint PRIMARY KEY REFERENCES public.memes(id) ON DELETE CASCADE,
    digest text NOT NULL,
    staged boolean NOT NULL DEFAULT false,
    queued_at timestamptz NOT NULL DEFAULT now()
);
CREATE OR REPLACE FUNCTION naiwa_ops.enqueue() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    IF NEW.deleted_at IS NULL AND NEW.merged_into_id IS NULL THEN
        INSERT INTO naiwa_ops.publish (meme_id, digest) VALUES (NEW.id, NEW.sha256)
        ON CONFLICT (meme_id) DO UPDATE SET digest = EXCLUDED.digest, staged = false, queued_at = now();
    ELSE
        DELETE FROM naiwa_ops.publish WHERE meme_id = NEW.id;
    END IF;
    RETURN NULL;
END $$;
REVOKE ALL ON FUNCTION naiwa_ops.enqueue() FROM PUBLIC;
CREATE OR REPLACE TRIGGER enqueue_media
AFTER INSERT OR UPDATE OF sha256, deleted_at, merged_into_id, media_version, media_owner_id ON memes
FOR EACH ROW EXECUTE FUNCTION naiwa_ops.enqueue();

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['memes','meme_tags','tags','series','similar_memes','users',
                              'avatars','user_likes','comments','comment_votes']
    LOOP
        EXECUTE format('CREATE OR REPLACE TRIGGER invalidate_edge AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE
                        ON public.%I FOR EACH STATEMENT EXECUTE FUNCTION naiwa_ops.invalidate()', t);
    END LOOP;
    FOREACH t IN ARRAY ARRAY['alembic_version','memes','meme_tags','tags','series','similar_memes','users',
          'avatars','user_likes','comments','comment_votes','submissions','sessions','notifications',
          'meme_merge_likes','meme_merges','auth_throttles','visitors','visitor_likes','restore_sources',
          'duplicate_candidates']
    LOOP
        EXECUTE format('REVOKE ALL ON public.%I FROM PUBLIC, anon, authenticated, service_role, naiwa_api', t);
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('DROP POLICY IF EXISTS naiwa_backend ON public.%I', t);
        EXECUTE format('CREATE POLICY naiwa_backend ON public.%I TO naiwa_api USING (true) WITH CHECK (true)', t);
    END LOOP;
END $$;
GRANT SELECT ON memes, meme_tags, tags, series, similar_memes, avatars, meme_merges, restore_sources TO naiwa_api;
GRANT UPDATE (likes, contributor_id, updated_at) ON memes TO naiwa_api;
-- SELECT FOR UPDATE 要求有列更新权限，限制策略阻止实际修改。
GRANT UPDATE (sort_order) ON avatars TO naiwa_api;
DROP POLICY IF EXISTS lock_only ON avatars;
CREATE POLICY lock_only ON avatars AS RESTRICTIVE FOR UPDATE TO naiwa_api USING (true) WITH CHECK (false);
GRANT SELECT, INSERT, UPDATE ON users TO naiwa_api;
GRANT SELECT, INSERT, DELETE ON user_likes, sessions, comments, submissions TO naiwa_api;
GRANT SELECT, DELETE ON meme_merge_likes TO naiwa_api;
GRANT SELECT, INSERT, UPDATE, DELETE ON comment_votes, auth_throttles, notifications TO naiwa_api;
GRANT USAGE ON SEQUENCE users_id_seq, comments_id_seq, submissions_id_seq, notifications_id_seq TO naiwa_api;
GRANT USAGE ON SCHEMA public, naiwa_ops TO naiwa_publisher;
GRANT SELECT, UPDATE (staged, queued_at), DELETE ON naiwa_ops.publish TO naiwa_publisher;
GRANT SELECT (id, sha256, width, height, extension, frame_count, duration_ms, media_owner_id, media_version, deleted_at, merged_into_id)
    ON memes TO naiwa_publisher;
DROP POLICY IF EXISTS naiwa_visible_media ON memes;
CREATE POLICY naiwa_visible_media ON memes FOR SELECT TO naiwa_publisher
    USING (deleted_at IS NULL AND merged_into_id IS NULL);

GRANT USAGE ON SEQUENCE avatars_id_seq, memes_id_seq, series_id_seq, tags_id_seq,
    duplicate_candidates_id_seq, meme_merges_id_seq, notifications_id_seq TO naiwa_admin;
GRANT SELECT (id, username, avatar_id, created_at, deleted_at, last_login_at),
    UPDATE (updated_at) ON users TO naiwa_admin;
CREATE POLICY naiwa_admin_read ON users FOR SELECT TO naiwa_admin USING (true);
CREATE POLICY naiwa_admin_lock ON users FOR UPDATE TO naiwa_admin USING (true) WITH CHECK (false);

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['avatars','comment_votes','comments','duplicate_candidates',
          'meme_merge_likes','meme_merges','meme_tags','memes','notifications','restore_sources',
          'series','similar_memes','submissions','tags','user_likes']
    LOOP
        EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON public.%I TO naiwa_admin', t);
        EXECUTE format('CREATE POLICY naiwa_management ON public.%I TO naiwa_admin USING (true) WITH CHECK (true)', t);
    END LOOP;

    FOR t IN SELECT tablename FROM pg_tables WHERE schemaname='public' LOOP
        EXECUTE format('CREATE POLICY naiwa_backup_read ON public.%I FOR SELECT TO naiwa_backup USING (true)', t);
    END LOOP;
END $$;
-- 图片回收与恢复只更新 deleted_at。物理删除会级联删除历史匿名点赞。
REVOKE DELETE ON public.memes FROM naiwa_admin;
GRANT USAGE ON SCHEMA naiwa_ops TO naiwa_backup;
GRANT SELECT ON ALL TABLES IN SCHEMA public, naiwa_ops TO naiwa_backup;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT ON ALL SEQUENCES IN SCHEMA public TO naiwa_backup;
COMMIT;
