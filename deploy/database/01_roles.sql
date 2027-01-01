-- 仅限全新的专用 Supabase 项目，在关闭 Data API 后由 postgres 运行。
BEGIN;
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_tables WHERE schemaname = 'public')
       OR EXISTS (SELECT FROM pg_roles WHERE rolname LIKE 'naiwa\_%')
       OR to_regnamespace('naiwa_ops') IS NOT NULL THEN
        RAISE EXCEPTION '目标项目已有表、角色或运维结构，停止初始化';
    END IF;
END $$;

CREATE ROLE naiwa_migrate LOGIN;
CREATE ROLE naiwa_api LOGIN;
CREATE ROLE naiwa_admin LOGIN;
CREATE ROLE naiwa_publisher LOGIN;
CREATE ROLE naiwa_backup LOGIN;
GRANT naiwa_migrate, naiwa_api, naiwa_admin, naiwa_publisher, naiwa_backup TO postgres;

REVOKE CREATE ON SCHEMA public FROM PUBLIC, anon, authenticated;
GRANT USAGE, CREATE ON SCHEMA public TO naiwa_migrate;
GRANT USAGE ON SCHEMA public TO naiwa_admin, naiwa_api, naiwa_publisher, naiwa_backup;
ALTER DEFAULT PRIVILEGES FOR ROLE naiwa_migrate IN SCHEMA public
    REVOKE ALL ON TABLES FROM anon, authenticated, service_role;
ALTER DEFAULT PRIVILEGES FOR ROLE naiwa_migrate IN SCHEMA public
    REVOKE ALL ON SEQUENCES FROM anon, authenticated, service_role;
ALTER ROLE naiwa_api SET statement_timeout = '9s';
ALTER ROLE naiwa_api SET lock_timeout = '3s';
ALTER ROLE naiwa_api SET idle_in_transaction_session_timeout = '15s';
COMMIT;
