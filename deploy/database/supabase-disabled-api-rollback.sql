-- 只撤销 supabase-disabled-api.sql 创建的空 schema 和角色设置。
BEGIN;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT FROM pg_db_role_setting s, unnest(s.setconfig) AS value
        WHERE s.setrole = 'authenticator'::regrole AND s.setdatabase = 0
          AND value = 'pgrst.db_schemas=pgrst_no_exposed_schemas'
    ) THEN
        RAISE EXCEPTION '角色配置与修复脚本不一致，请先核对原配置';
    END IF;
END
$$;

ALTER ROLE authenticator RESET pgrst.db_schemas;
DROP SCHEMA pgrst_no_exposed_schemas RESTRICT;
NOTIFY pgrst;
COMMIT;
