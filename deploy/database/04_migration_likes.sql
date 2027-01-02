-- Optional maintenance window only. Require separate operator approval, after 03_admin_health.sql.
BEGIN;
SET LOCAL lock_timeout = '3s';
SET LOCAL search_path = pg_catalog;
DO $$
BEGIN
    IF (SELECT version_num FROM public.alembic_version) IS DISTINCT FROM 'pg_0020'
       OR NOT EXISTS (SELECT FROM pg_class WHERE oid='public.visitor_likes'::regclass
                      AND relowner='naiwa_migrate'::regrole AND relrowsecurity)
       OR NOT has_column_privilege('naiwa_admin','public.alembic_version','version_num','SELECT')
       OR has_any_column_privilege('naiwa_admin','public.visitor_likes','SELECT,INSERT,UPDATE,REFERENCES')
       OR has_table_privilege('naiwa_admin','public.visitor_likes','DELETE,TRUNCATE,TRIGGER')
       -- Both parent tables can cascade deletes into visitor_likes.
       OR has_table_privilege('naiwa_admin','public.memes','DELETE,TRUNCATE')
       OR has_any_column_privilege('naiwa_admin','public.visitors','SELECT,INSERT,UPDATE,REFERENCES')
       OR has_table_privilege('naiwa_admin','public.visitors','DELETE,TRUNCATE,TRIGGER')
       OR EXISTS (SELECT FROM pg_policies WHERE schemaname='public' AND tablename='visitor_likes'
                  AND cmd IN ('SELECT','ALL') AND permissive='RESTRICTIVE') THEN
        RAISE EXCEPTION '请核对版本、RLS 和原有授权，禁止覆盖已有权限';
    END IF;
END $$;
CREATE POLICY naiwa_migration_likes ON public.visitor_likes FOR SELECT TO naiwa_admin USING (true);
GRANT SELECT (meme_id) ON public.visitor_likes TO naiwa_admin;
SET LOCAL ROLE naiwa_admin;
DO $$
BEGIN
    IF NOT row_security_active('public.visitor_likes')
       OR has_column_privilege('public.visitor_likes','meme_id','SELECT WITH GRANT OPTION')
       OR has_column_privilege('public.visitor_likes','visitor_hash','SELECT') THEN
        RAISE EXCEPTION '后台权限异常';
    END IF;
    PERFORM meme_id FROM public.visitor_likes LIMIT 1;
END $$;
COMMIT;
