-- B5: reporting queries, read from the replica.
-- Breach = lead time of 300 s or more, as in sla.sql.
-- Finished = has finished_at, failed tasks included.

-- One row per agent, per region, and for the fleet.
-- Unassigned tasks keep a row, so the total is every task.
-- name: pg_report_rollup
WITH graded AS (
    SELECT CASE
               WHEN t.agent_id IS NULL THEN '(unassigned)'
               ELSE COALESCE(a.region, '(no region)')
           END AS region,
           t.agent_id,
           a.name,
           t.status,
           t.finished_at,
           EXTRACT(EPOCH FROM t.finished_at - t.created_at)
               AS lead_time_s
    FROM tasks AS t
    LEFT JOIN agents AS a ON a.id = t.agent_id
)
SELECT CASE
           WHEN GROUPING(region) = 1 THEN 'fleet'
           WHEN GROUPING(agent_id) = 1 THEN 'region'
           ELSE 'agent'
       END AS level,
       region,
       agent_id,
       name,
       COUNT(*) AS n_tasks,
       COUNT(finished_at) AS n_finished,
       COUNT(*) FILTER (WHERE status = 'failed') AS n_failed,
       COUNT(*) FILTER (WHERE lead_time_s >= 300) AS n_breaches,
       ROUND(AVG(lead_time_s), 1) AS avg_lead_time_s
FROM graded
GROUP BY ROLLUP (region, (agent_id, name))
ORDER BY GROUPING(region) DESC, region,
         GROUPING(agent_id) DESC, agent_id;

-- name: pg_report_funnel
SELECT COUNT(*) AS created,
       COUNT(started_at) AS started,
       COUNT(finished_at) AS finished,
       COUNT(*) FILTER (
           WHERE EXTRACT(EPOCH FROM finished_at - created_at) < 300
       ) AS within_sla,
       COUNT(*) FILTER (WHERE status = 'failed') AS failed
FROM tasks;

-- Agents that joined in the same week (Monday, UTC).
-- Idle agents count: they pull tasks per agent down.
-- name: pg_report_cohorts
WITH per_agent AS (
    SELECT a.id,
           CAST(DATE_TRUNC('week', a.created_at AT TIME ZONE 'UTC')
                AS DATE) AS joined_week,
           COUNT(t.id) AS n_tasks,
           COUNT(t.finished_at) AS n_finished,
           COUNT(*) FILTER (WHERE t.status = 'failed') AS n_failed,
           COUNT(*) FILTER (
               WHERE EXTRACT(EPOCH FROM t.finished_at - t.created_at)
                     >= 300
           ) AS n_breaches,
           SUM(EXTRACT(EPOCH FROM t.finished_at - t.started_at))
               AS run_s
    FROM agents AS a
    LEFT JOIN tasks AS t ON t.agent_id = a.id
    GROUP BY a.id, a.created_at
)
SELECT joined_week,
       COUNT(*) AS n_agents,
       SUM(n_tasks) AS n_tasks,
       ROUND(AVG(n_tasks), 1) AS tasks_per_agent,
       ROUND(100.0 * SUM(n_failed) / NULLIF(SUM(n_finished), 0), 1)
           AS failed_pct,
       ROUND(100.0 * SUM(n_breaches) / NULLIF(SUM(n_finished), 0), 1)
           AS breach_pct,
       ROUND(SUM(run_s) / NULLIF(SUM(n_finished), 0), 1)
           AS avg_run_time_s
FROM per_agent
GROUP BY joined_week
ORDER BY joined_week;

-- --- Replica state and lag -------------------------------------------

-- in_recovery is false on a primary.
-- receiving: a WAL receiver is connected to the primary.
-- name: pg_replica_state
SELECT pg_is_in_recovery() AS in_recovery,
       pg_last_xact_replay_timestamp() AS last_change_at,
       EXISTS (
           SELECT 1 FROM pg_stat_wal_receiver WHERE pid IS NOT NULL
       ) AS receiving;

-- Primary only: end of the WAL written so far.
-- name: pg_wal_position
SELECT CAST(pg_current_wal_lsn() AS TEXT) AS lsn;

-- Replica only: has it replayed up to lsn?
-- name: pg_wal_replayed
SELECT pg_last_wal_replay_lsn() >= CAST(:lsn AS PG_LSN) AS done;
