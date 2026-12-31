"""PostgreSQL catalog projections for public and naiwa_ops. Never query application rows."""

# Only fixed, internal query fragments are interpolated. No object name comes from the CLI.
RELATIONS = """
    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname IN ('public','naiwa_ops') AND c.relkind IN ('r','p','v','m','f','S')
"""
CATALOG = f"""
WITH rel AS (
    SELECT c.*, n.nspname {RELATIONS}
), enums AS (
    SELECT t.oid, t.typname, t.typowner, t.typacl, n.nspname
    FROM pg_type t JOIN pg_namespace n ON n.oid=t.typnamespace
    WHERE n.nspname IN ('public','naiwa_ops') AND t.typtype='e'
), routines AS (
    SELECT p.*, n.nspname, oidvectortypes(p.proargtypes) AS signature
    FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
    WHERE n.nspname IN ('public','naiwa_ops') AND p.prokind IN ('f','p','w')
)
"""

# The first column is an array so identifiers containing dots, spaces or quotes stay distinct.
# Fields ending in _sql are fingerprinted before the snapshot is constructed.
QUERIES = {
    "schema": """
        SELECT ARRAY[nspname] AS path, pg_get_userbyid(nspowner) AS owner
        FROM pg_namespace WHERE nspname IN ('public','naiwa_ops')
    """,
    "enum": """
        SELECT ARRAY[t.nspname,t.typname] AS path, pg_get_userbyid(t.typowner) AS owner,
               array_to_json(ARRAY(
                   SELECT e.enumlabel FROM pg_enum e WHERE e.enumtypid=t.oid ORDER BY e.enumsortorder
               ))::text AS labels_sql
        FROM enums t
    """,
    "table": """
        SELECT ARRAY[nspname, relname] AS path, relkind AS kind, relpersistence AS persistence,
               relreplident AS replica_identity,
               pg_get_userbyid(relowner) AS owner, relrowsecurity AS rls, relforcerowsecurity AS force_rls,
               CASE WHEN relkind IN ('v','m') THEN pg_get_viewdef(oid) END AS view_sql,
               CASE WHEN relkind = 'v' THEN coalesce((
                   SELECT option_value::boolean FROM pg_options_to_table(reloptions)
                   WHERE option_name = 'security_invoker'
               ), false) END AS security_invoker,
               CASE WHEN relkind = 'v' THEN coalesce((
                   SELECT option_value::boolean FROM pg_options_to_table(reloptions)
                   WHERE option_name = 'security_barrier'
               ), false) END AS security_barrier,
               CASE WHEN relkind = 'v' THEN (
                   SELECT lower(option_value) FROM pg_options_to_table(reloptions)
                   WHERE option_name = 'check_option'
               ) END AS check_option,
               ARRAY(
                   SELECT quote_ident(n.nspname) || '.' || quote_ident(p.relname)
                   FROM pg_inherits i JOIN pg_class p ON p.oid=i.inhparent
                   JOIN pg_namespace n ON n.oid=p.relnamespace
                   WHERE i.inhrelid=r.oid ORDER BY i.inhseqno
               ) AS parents,
               pg_get_partkeydef(oid) AS partition_key_sql,
               pg_get_expr(relpartbound,oid) AS partition_bound_sql
        FROM rel r WHERE relkind <> 'S'
    """,
    "column": """
        SELECT ARRAY[r.nspname,r.relname,a.attname] AS path,
               row_number() OVER (PARTITION BY r.oid ORDER BY a.attnum) AS position,
               format_type(a.atttypid,a.atttypmod) AS type, NOT a.attnotnull AS nullable,
               coalesce(NOT nn.convalidated, false) AS not_null_pending,
               coalesce(nn.connoinherit, false) AS not_null_no_inherit,
               a.attidentity AS identity, a.attgenerated AS generated,
               a.attcollation::regcollation::text AS collation,
               pg_get_expr(d.adbin,d.adrelid) AS default_sql
        FROM rel r JOIN pg_attribute a ON a.attrelid=r.oid
        LEFT JOIN pg_attrdef d ON d.adrelid=r.oid AND d.adnum=a.attnum
        -- PostgreSQL 18 can mark NOT NULL as unvalidated or non-inheritable.
        -- Compare those flags by column without adding generated constraint names.
        LEFT JOIN pg_constraint nn ON nn.conrelid=r.oid AND nn.contype='n' AND nn.conkey[1]=a.attnum
        WHERE r.relkind <> 'S' AND a.attnum > 0 AND NOT a.attisdropped
    """,
    "constraint": """
        SELECT ARRAY[r.nspname,r.relname,k.conname] AS path, k.contype AS kind,
               k.convalidated AS validated, k.condeferrable AS deferrable, k.condeferred AS deferred,
               pg_get_constraintdef(k.oid) AS definition_sql,
               -- Both check and action triggers belong to the FK. Their generated
               -- names contain local OIDs. The RI function also distinguishes
               -- the two UPDATE triggers of a self-referencing key.
               ARRAY(
                   SELECT (t.tgrelid::regclass::text || '/' || f.proname::text || '/' ||
                           t.tgtype::text || '/' || t.tgenabled::text) COLLATE "C"
                   FROM pg_trigger t JOIN pg_proc f ON f.oid=t.tgfoid
                   WHERE k.contype='f' AND t.tgconstraint=k.oid AND t.tgisinternal
                   ORDER BY 1
               ) AS fk_triggers
        FROM rel r JOIN pg_constraint k ON k.conrelid=r.oid
        -- Column nullability is already captured above, including on PostgreSQL 18.
        WHERE k.contype <> 'n'
    """,
    "index": """
        SELECT ARRAY[r.nspname,r.relname,c.relname] AS path, i.indisunique AS unique_index,
               i.indisvalid AS valid, i.indisprimary AS primary_key, i.indisreplident AS replica_identity,
               pg_get_indexdef(i.indexrelid) AS definition_sql
        FROM rel r JOIN pg_index i ON i.indrelid=r.oid JOIN pg_class c ON c.oid=i.indexrelid
    """,
    "sequence": """
        SELECT ARRAY[r.nspname,r.relname] AS path, s.seqtypid::regtype::text AS type,
               s.seqstart AS start_value, s.seqincrement AS increment, s.seqmin AS minimum,
               s.seqmax AS maximum, s.seqcache AS cache, s.seqcycle AS cycle,
               r.relpersistence AS persistence, pg_get_userbyid(r.relowner) AS owner,
               d.refobjid::regclass::text AS owned_table, a.attname AS owned_column
        FROM rel r JOIN pg_sequence s ON r.oid=s.seqrelid
        LEFT JOIN pg_depend d ON d.classid='pg_class'::regclass AND d.objid=r.oid
             AND d.refclassid='pg_class'::regclass AND d.deptype IN ('a','i')
        LEFT JOIN pg_attribute a ON a.attrelid=d.refobjid AND a.attnum=d.refobjsubid
    """,
    "trigger": """
        SELECT ARRAY[r.nspname,r.relname,t.tgname] AS path, t.tgenabled AS enabled,
               pg_get_triggerdef(t.oid) AS definition_sql
        FROM rel r JOIN pg_trigger t ON t.tgrelid=r.oid WHERE NOT t.tgisinternal
    """,
    "function": """
        SELECT ARRAY[nspname::text,proname,signature] AS path, prokind AS kind,
               pg_get_userbyid(proowner) AS owner, prosecdef AS security_definer,
               pg_get_functiondef(oid) AS definition_sql
        FROM routines
    """,
    "policy": """
        SELECT ARRAY[r.nspname,r.relname,p.polname] AS path, p.polcmd AS command,
               p.polpermissive AS permissive,
               ARRAY(SELECT CASE WHEN id=0 THEN 'PUBLIC' ELSE pg_get_userbyid(id) END
                     FROM unnest(p.polroles) id ORDER BY 1) AS roles,
               pg_get_expr(p.polqual,r.oid) AS using_sql,
               pg_get_expr(p.polwithcheck,r.oid) AS check_sql
        FROM rel r JOIN pg_policy p ON p.polrelid=r.oid
    """,
    "grant": """
        SELECT x.obj || ARRAY[CASE WHEN g.grantee=0 THEN 'PUBLIC' ELSE pg_get_userbyid(g.grantee) END,
                              g.privilege_type,pg_get_userbyid(g.grantor)]::text[] AS path,
               g.is_grantable AS grantable
        FROM (
            SELECT ARRAY[nspname::text,'schema'] AS obj, coalesce(nspacl,acldefault('n',nspowner)) AS acl
            FROM pg_namespace WHERE nspname IN ('public','naiwa_ops')
            UNION ALL
            SELECT ARRAY[nspname::text,'enum',typname], coalesce(typacl,acldefault('T',typowner))
            FROM enums
            UNION ALL
            SELECT ARRAY[nspname::text,'relation',relname],
                   coalesce(relacl,acldefault(CASE WHEN relkind='S' THEN 's' ELSE 'r' END::"char",relowner))
            FROM rel
            UNION ALL
            SELECT ARRAY[r.nspname::text,'column',r.relname,a.attname],a.attacl
            FROM rel r JOIN pg_attribute a ON a.attrelid=r.oid
            WHERE a.attnum > 0 AND NOT a.attisdropped AND a.attacl IS NOT NULL
            UNION ALL
            SELECT ARRAY[nspname::text,'function',proname,signature], coalesce(proacl,acldefault('f',proowner))
            FROM routines
            UNION ALL
            SELECT ARRAY[n.nspname::text,'default',pg_get_userbyid(d.defaclrole),d.defaclobjtype::text],d.defaclacl
            FROM pg_default_acl d JOIN pg_namespace n ON n.oid=d.defaclnamespace
            WHERE n.nspname IN ('public','naiwa_ops')
        ) x CROSS JOIN LATERAL aclexplode(x.acl) g
    """,
}
