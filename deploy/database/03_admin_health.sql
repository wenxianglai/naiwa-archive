-- 新库在 02_operations.sql 后执行。存量库先升级到 pg_0020，再执行本文件补齐列权限。
BEGIN;
SET LOCAL lock_timeout = '3s';
SET LOCAL search_path = pg_catalog;

DO $$
BEGIN
    IF (SELECT version_num FROM public.alembic_version) IS DISTINCT FROM 'pg_0020'
       OR NOT (SELECT relrowsecurity FROM pg_class WHERE oid = 'public.alembic_version'::regclass)
       OR (SELECT relrowsecurity FROM pg_class WHERE oid = 'naiwa_ops.publish'::regclass) THEN
        RAISE EXCEPTION '请先核对迁移版本和两张表的行级安全策略';
    END IF;
END $$;

-- Existing Publisher grants enumerate the original columns. Never rerun 02 on an existing schema.
GRANT SELECT (frame_count, duration_ms) ON public.memes TO naiwa_publisher;
GRANT SELECT (version_num) ON public.alembic_version TO naiwa_admin;
DROP POLICY IF EXISTS naiwa_admin_health ON public.alembic_version;
CREATE POLICY naiwa_admin_health ON public.alembic_version FOR SELECT TO naiwa_admin USING (true);

GRANT USAGE ON SCHEMA naiwa_ops TO naiwa_admin;
GRANT SELECT (queued_at) ON naiwa_ops.publish TO naiwa_admin;
COMMIT;
