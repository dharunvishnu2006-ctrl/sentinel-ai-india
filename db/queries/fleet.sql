-- Fleet questions for the dashboard. :now is a bound time.
-- run_time_s = started_at -> finished_at (time on the agent).
-- Averages show tenths, exact half up, in whole numbers:
--   (20 * SUM + COUNT) / (2 * COUNT) / 10.0, integer division.
-- ROUND(AVG(), 1) rounds a float: 9138 / 40 = 228.45 is stored
-- as 228.4499..., so ROUND gives 228.4 where 228.5 is right.

-- name: active_agents
SELECT id, name, kind, rack, supervisor_id
FROM agents
WHERE id IN (
    SELECT agent_id
    FROM agent_status_history
    WHERE is_current = 1 AND status = 'active'
)
ORDER BY id;

-- name: agent_names
SELECT id, name
FROM agents
ORDER BY id;

-- name: slowest_10
SELECT agent_id,
       COUNT(*) AS n_runs,
       (20 * SUM(unixepoch(finished_at) - unixepoch(started_at))
        + COUNT(*)) / (2 * COUNT(*)) / 10.0
           AS avg_run_time_s
FROM tasks
WHERE started_at IS NOT NULL AND finished_at IS NOT NULL
GROUP BY agent_id
ORDER BY avg_run_time_s DESC, agent_id
LIMIT 10;

-- name: queued_over_5_min
SELECT id, agent_id, urgency, name, created_at,
       unixepoch(:now) - unixepoch(created_at) AS queued_s
FROM tasks
WHERE started_at IS NULL
  AND unixepoch(:now) - unixepoch(created_at) > 300
ORDER BY created_at, id;

-- B2: the same two tables, names joined in SQL.

-- name: slowest_10_named
SELECT a.id AS agent_id,
       a.name,
       COUNT(*) AS n_runs,
       (20 * SUM(unixepoch(t.finished_at) - unixepoch(t.started_at))
        + COUNT(*)) / (2 * COUNT(*)) / 10.0
           AS avg_run_time_s
FROM tasks AS t
INNER JOIN agents AS a ON a.id = t.agent_id
WHERE t.started_at IS NOT NULL AND t.finished_at IS NOT NULL
GROUP BY a.id, a.name
ORDER BY avg_run_time_s DESC, a.id
LIMIT 10;

-- name: queued_over_5_min_named
SELECT t.id,
       a.name,
       t.urgency,
       t.name AS task_name,
       t.created_at,
       unixepoch(:now) - unixepoch(t.created_at) AS queued_s
FROM tasks AS t
INNER JOIN agents AS a ON a.id = t.agent_id
WHERE t.started_at IS NULL
  AND unixepoch(:now) - unixepoch(t.created_at) > 300
ORDER BY t.created_at, t.id;
