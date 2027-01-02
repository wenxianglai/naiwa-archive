-- 在专用部署库升级到 pg_0020 后执行，可重复运行。
BEGIN;
SET LOCAL lock_timeout = '3s';
SET LOCAL search_path = pg_catalog;
DO $$
BEGIN
    IF (SELECT version_num FROM public.alembic_version) IS DISTINCT FROM 'pg_0020'
       OR NOT (SELECT relrowsecurity FROM pg_class WHERE oid = 'public.users'::regclass)
       OR NOT (SELECT relrowsecurity FROM pg_class WHERE oid = 'public.sessions'::regclass) THEN
        RAISE EXCEPTION '请先核对账号迁移版本和行级安全策略';
    END IF;
END $$;

GRANT SELECT (restrictions, custom_avatar), UPDATE (restrictions) ON public.users TO naiwa_admin;
DROP POLICY IF EXISTS naiwa_admin_lock ON public.users;
CREATE POLICY naiwa_admin_lock ON public.users FOR UPDATE TO naiwa_admin
    USING (deleted_at IS NULL) WITH CHECK (deleted_at IS NULL);

-- 先在同一事务中封禁，再撤销该用户的会话。后台不能读取令牌或撤销正常账号的会话。
GRANT SELECT (user_id), DELETE ON public.sessions TO naiwa_admin;
DROP POLICY IF EXISTS naiwa_banned_sessions ON public.sessions;
CREATE POLICY naiwa_banned_sessions ON public.sessions TO naiwa_admin
    USING (EXISTS (SELECT FROM public.users u WHERE u.id = user_id AND u.restrictions::jsonb ? 'ban'))
    WITH CHECK (false);
COMMIT;
