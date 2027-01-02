-- 只读检查。不会插入测试用户或推进编号。
BEGIN READ ONLY;
DO $$
BEGIN
    IF (SELECT version_num FROM public.alembic_version) IS DISTINCT FROM 'pg_0020'
       OR (SELECT count(*) FROM naiwa_ops.revision WHERE singleton) <> 1 THEN
        RAISE EXCEPTION '版本或缓存标识不符';
    END IF;
    IF (SELECT count(*) FROM pg_constraint
        WHERE conrelid = 'public.memes'::regclass AND convalidated
        AND conname IN ('ck_extension', 'ck_media_frames')) <> 2
        OR NOT has_column_privilege('naiwa_publisher', 'public.memes', 'frame_count', 'SELECT')
        OR NOT has_column_privilege('naiwa_publisher', 'public.memes', 'duration_ms', 'SELECT')
    THEN RAISE EXCEPTION '请检查 GIF 媒体约束与发布器只读授权'; END IF;
    IF EXISTS (
        SELECT FROM pg_class t
        WHERE t.relnamespace = 'public'::regnamespace AND t.relkind IN ('r', 'p') AND (
            NOT t.relrowsecurity OR
            has_any_column_privilege('anon', t.oid, 'SELECT,INSERT,UPDATE') OR
            has_any_column_privilege('authenticated', t.oid, 'SELECT,INSERT,UPDATE') OR
            has_table_privilege('anon', t.oid, 'DELETE,TRUNCATE') OR
            has_table_privilege('authenticated', t.oid, 'DELETE,TRUNCATE') OR
            NOT has_table_privilege('naiwa_backup', t.oid, 'SELECT') OR
            has_any_column_privilege('naiwa_backup', t.oid, 'UPDATE,INSERT') OR
            has_table_privilege('naiwa_backup', t.oid, 'DELETE,TRUNCATE')
        )
    ) THEN RAISE EXCEPTION '请检查公开表的 RLS、备份与访问权限'; END IF;
    IF has_table_privilege('naiwa_api', 'public.memes', 'DELETE')
       OR has_table_privilege('naiwa_admin', 'public.memes', 'DELETE,TRUNCATE')
       OR has_table_privilege('naiwa_admin', 'public.visitors', 'DELETE,TRUNCATE')
       OR has_any_column_privilege('naiwa_publisher', 'public.users', 'SELECT')
       OR has_column_privilege('naiwa_admin', 'public.users', 'password_hash', 'SELECT')
       OR has_table_privilege('naiwa_api', 'naiwa_ops.publish', 'SELECT')
       OR has_column_privilege('naiwa_api', 'public.memes', 'deleted_at', 'UPDATE')
       OR has_schema_privilege('naiwa_api', 'public', 'CREATE')
       OR has_table_privilege('naiwa_api', 'naiwa_ops.revision', 'UPDATE')
       OR EXISTS (SELECT FROM pg_roles WHERE rolname IN
           ('naiwa_api','naiwa_admin','naiwa_backup','naiwa_publisher','naiwa_migrate')
           AND (rolsuper OR rolbypassrls OR rolcreatedb OR rolcreaterole OR rolreplication))
    THEN RAISE EXCEPTION '请核对运行角色权限'; END IF;
    IF has_schema_privilege('naiwa_admin', 'naiwa_ops', 'CREATE')
       OR has_any_column_privilege('naiwa_admin', 'naiwa_ops.revision', 'SELECT')
       OR EXISTS (
           SELECT FROM (VALUES
               ('public.alembic_version'::regclass, 'version_num'),
               ('naiwa_ops.publish'::regclass, 'queued_at')
           ) AS allowed(tbl, col)
           JOIN pg_attribute a ON a.attrelid = allowed.tbl AND a.attnum > 0 AND NOT a.attisdropped
           WHERE has_any_column_privilege('naiwa_admin', allowed.tbl, 'INSERT,UPDATE,REFERENCES')
              OR has_table_privilege('naiwa_admin', allowed.tbl, 'DELETE,TRUNCATE,TRIGGER')
              OR has_column_privilege('naiwa_admin', allowed.tbl, a.attnum, 'SELECT') <> (a.attname = allowed.col)
       )
    THEN RAISE EXCEPTION '后台只应读取迁移版本和发布队列的入队时间'; END IF;
END $$;

SET LOCAL ROLE naiwa_admin;
DO $$
BEGIN
    IF (SELECT version_num FROM public.alembic_version) IS DISTINCT FROM 'pg_0020'
       OR row_security_active('naiwa_ops.publish') THEN
        RAISE EXCEPTION '后台无法读取迁移版本或完整的发布队列';
    END IF;
    PERFORM queued_at FROM naiwa_ops.publish LIMIT 1;
END $$;
COMMIT;
