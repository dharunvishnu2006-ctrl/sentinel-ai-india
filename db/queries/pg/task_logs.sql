-- B4: one week of task_logs (partition pruning).
-- The range sits on the partition key, so the planner
-- reads only the months the week overlaps.

-- name: pg_task_logs_week
SELECT status, COUNT(*) AS n
FROM task_logs
WHERE at >= CAST(:start AS TIMESTAMPTZ)
  AND at < CAST(:stop AS TIMESTAMPTZ)
GROUP BY status
ORDER BY status;

-- name: pg_explain_task_logs_week
EXPLAIN (COSTS OFF)
SELECT status, COUNT(*) AS n
FROM task_logs
WHERE at >= CAST(:start AS TIMESTAMPTZ)
  AND at < CAST(:stop AS TIMESTAMPTZ)
GROUP BY status
ORDER BY status;

-- Partitions of task_logs, by name.
-- name: pg_task_logs_partitions
SELECT CAST(c.relname AS TEXT) AS partition_name
FROM pg_inherits AS i
INNER JOIN pg_class AS c ON c.oid = i.inhrelid
WHERE i.inhparent = CAST('task_logs' AS REGCLASS)
ORDER BY partition_name;
