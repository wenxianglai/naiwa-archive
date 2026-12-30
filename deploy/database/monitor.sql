SELECT pg_size_pretty(pg_database_size(current_database())) AS database_size;
SELECT state, count(*) FROM pg_stat_activity WHERE datname = current_database() GROUP BY state;
SELECT staged, count(*) AS pending, min(queued_at) AS oldest FROM naiwa_ops.publish GROUP BY staged;
SELECT count(*) AS pending, pg_size_pretty(coalesce(sum(octet_length(payload)),0)::bigint) AS payload_size
FROM public.submissions WHERE status = 'pending';
-- 启用 pg_stat_statements 后使用迁移账号查看。避免记录请求参数。
SELECT queryid, calls, mean_exec_time, max_exec_time, total_exec_time
FROM pg_stat_statements WHERE userid = 'naiwa_api'::regrole ORDER BY total_exec_time DESC LIMIT 15;
