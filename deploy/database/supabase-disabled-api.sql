-- 仅适用于已在 Supabase 控制台关闭 Data API 且就绪检查因占位 schema 不存在而失败的项目。
-- 先检查 authenticator 没有自定义的暴露范围。保留既有设置，遇到冲突即中止。
BEGIN;

DO $$
BEGIN
    IF EXISTS (
        SELECT FROM pg_db_role_setting s, unnest(s.setconfig) AS value
        WHERE s.setrole = 'authenticator'::regrole
          AND split_part(value, '=', 1) = 'pgrst.db_schemas'
    ) THEN
        RAISE EXCEPTION 'authenticator 已配置 pgrst.db_schemas，请先核对原配置';
    END IF;
END
$$;

CREATE SCHEMA pgrst_no_exposed_schemas;
REVOKE ALL ON SCHEMA pgrst_no_exposed_schemas FROM PUBLIC, anon, authenticated, authenticator;
ALTER ROLE authenticator SET pgrst.db_schemas = 'pgrst_no_exposed_schemas';
NOTIFY pgrst;
COMMIT;
