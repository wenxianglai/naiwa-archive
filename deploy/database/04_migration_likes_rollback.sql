-- Remove only the optional migration privilege. Never delete historical likes.
BEGIN;
SET LOCAL lock_timeout = '3s';
SET LOCAL search_path = pg_catalog;
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_policies WHERE schemaname='public' AND tablename='visitor_likes'
                   AND policyname='naiwa_migration_likes' AND cmd='SELECT' AND qual='true'
                   AND permissive='PERMISSIVE' AND roles=ARRAY['naiwa_admin']::name[]) THEN
        RAISE EXCEPTION '找不到预期的迁移策略，请核对原有授权';
    END IF;
END $$;
DROP POLICY naiwa_migration_likes ON public.visitor_likes;
REVOKE SELECT (meme_id) ON public.visitor_likes FROM naiwa_admin;
DO $$
BEGIN
    IF has_any_column_privilege('naiwa_admin','public.visitor_likes','SELECT') THEN
        RAISE EXCEPTION '仍有其他授权，请人工核对';
    END IF;
END $$;
COMMIT;
