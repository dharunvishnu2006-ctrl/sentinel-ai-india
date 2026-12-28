
-- Two duration measures, named the same everywhere:
--   lead_time_s = created_at -> finished_at (queue wait included).
--                 The SLA grade uses this one.
--   run_time_s  = started_at -> finished_at (time on the agent).
-- Grades: SLA_OK < 60 s, SLA_WARN < 300 s,
--         SLA_BREACH <= 900 s, else SLA_CRITICAL.

-- name: sla_by_agent
SELECT agent_id,
       COUNT(*) AS n_tasks,
       COUNT(finished_at) AS n_finished,
       -- Tenths, exact half up (see fleet.sql).
       (20 * SUM(lead_time_s) + COUNT(lead_time_s))
           / (2 * COUNT(lead_time_s)) / 10.0 AS avg_lead_time_s,
       MAX(lead_time_s) AS max_lead_time_s,
       (20 * SUM(run_time_s) + COUNT(run_time_s))
           / (2 * COUNT(run_time_s)) / 10.0 AS avg_run_time_s,
       MAX(run_time_s) AS max_run_time_s,
       CASE
           WHEN AVG(lead_time_s) < 60 THEN 'SLA_OK'
           WHEN AVG(lead_time_s) < 300 THEN 'SLA_WARN'
           WHEN AVG(lead_time_s) <= 900 THEN 'SLA_BREACH'
           ELSE 'SLA_CRITICAL'
       END AS sla_grade
FROM (
    SELECT agent_id, finished_at,
           unixepoch(finished_at) - unixepoch(created_at)
               AS lead_time_s,
           unixepoch(finished_at) - unixepoch(started_at)
               AS run_time_s
    FROM tasks
)
GROUP BY agent_id
HAVING COUNT(*) > 50
ORDER BY agent_id;

-- name: task_sla
SELECT id, agent_id,
       unixepoch(finished_at) - unixepoch(created_at) AS lead_time_s,
       CASE
           WHEN unixepoch(finished_at) - unixepoch(created_at) < 60
               THEN 'SLA_OK'
           WHEN unixepoch(finished_at) - unixepoch(created_at) < 300
               THEN 'SLA_WARN'
           WHEN unixepoch(finished_at) - unixepoch(created_at) <= 900
               THEN 'SLA_BREACH'
           ELSE 'SLA_CRITICAL'
       END AS sla_grade
FROM tasks
WHERE finished_at IS NOT NULL
ORDER BY id;

-- name: sla_grade_counts
SELECT CASE
           WHEN unixepoch(finished_at) - unixepoch(created_at) < 60
               THEN 'SLA_OK'
           WHEN unixepoch(finished_at) - unixepoch(created_at) < 300
               THEN 'SLA_WARN'
           WHEN unixepoch(finished_at) - unixepoch(created_at) <= 900
               THEN 'SLA_BREACH'
           ELSE 'SLA_CRITICAL'
       END AS sla_grade,
       COUNT(*) AS n_tasks
FROM tasks
WHERE finished_at IS NOT NULL
GROUP BY sla_grade
ORDER BY sla_grade;

-- name: breaches_by_hour
SELECT CAST(strftime('%H', created_at) AS INTEGER) AS hour,
       COUNT(*) AS breaches
FROM tasks
WHERE finished_at IS NOT NULL
  AND unixepoch(finished_at) - unixepoch(created_at) >= 300
GROUP BY hour
ORDER BY hour;

-- name: task_age
SELECT id, agent_id, status, created_at,
       unixepoch(:now) - unixepoch(created_at) AS age_s
FROM tasks
WHERE finished_at IS NULL
ORDER BY age_s DESC, id
LIMIT :limit;
