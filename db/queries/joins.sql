-- B2 step 1: reading across tables with joins.
-- run_time_s = started_at -> finished_at (time on the agent).
-- Fleet average = mean over every finished run (task-weighted).

-- name: agents_inner_tasks
-- One row per (agent, task); idle agents drop out.
SELECT a.id AS agent_id, a.name, t.id AS task_id, t.status
FROM agents AS a
INNER JOIN tasks AS t ON t.agent_id = a.id
ORDER BY a.id, t.id;

-- name: agents_left_tasks
-- Idle agents kept once, with NULL task columns.
SELECT a.id AS agent_id, a.name, t.id AS task_id, t.status
FROM agents AS a
LEFT JOIN tasks AS t ON t.agent_id = a.id
ORDER BY a.id, t.id;

-- name: count_agents_inner_tasks
SELECT COUNT(*) AS n
FROM agents AS a
INNER JOIN tasks AS t ON t.agent_id = a.id;

-- name: count_agents_left_tasks
SELECT COUNT(*) AS n
FROM agents AS a
LEFT JOIN tasks AS t ON t.agent_id = a.id;

-- name: idle_agents
SELECT a.id, a.name, a.kind, a.rack, a.created_at
FROM agents AS a
LEFT JOIN tasks AS t ON t.agent_id = a.id
WHERE t.id IS NULL
ORDER BY a.id;

-- name: heartbeat_coverage
-- FULL OUTER JOIN: agents without beats AND beats without agents.
SELECT a.id AS agent_id,
       a.name,
       h.agent_id AS beat_agent_id,
       h.last_beat,
       CASE
           WHEN a.id IS NULL THEN 'unknown_agent'
           WHEN h.agent_id IS NULL THEN 'no_heartbeat'
           ELSE 'ok'
       END AS coverage
FROM agents AS a
FULL OUTER JOIN (
    SELECT agent_id, MAX(at) AS last_beat
    FROM heartbeats
    GROUP BY agent_id
) AS h ON h.agent_id = a.id
ORDER BY COALESCE(a.id, h.agent_id);

-- name: heartbeat_orphans
SELECT a.id AS agent_id,
       a.name,
       h.agent_id AS beat_agent_id,
       h.last_beat,
       CASE
           WHEN a.id IS NULL THEN 'unknown_agent'
           ELSE 'no_heartbeat'
       END AS coverage
FROM agents AS a
FULL OUTER JOIN (
    SELECT agent_id, MAX(at) AS last_beat
    FROM heartbeats
    GROUP BY agent_id
) AS h ON h.agent_id = a.id
WHERE a.id IS NULL OR h.agent_id IS NULL
ORDER BY COALESCE(a.id, h.agent_id);

-- name: agent_supervisor
-- Self join: the same table twice.
SELECT a.id AS agent_id,
       a.name,
       s.id AS supervisor_id,
       s.name AS supervisor_name
FROM agents AS a
LEFT JOIN agents AS s ON s.id = a.supervisor_id
ORDER BY a.id;

-- name: slower_than_fleet_correlated
-- The inner AVG re-runs once per agent row.
SELECT a.id AS agent_id,
       a.name,
       -- Tenths, exact half up (see fleet.sql).
       (
           SELECT (20 * SUM(unixepoch(t.finished_at)
                            - unixepoch(t.started_at))
                   + COUNT(*)) / (2 * COUNT(*)) / 10.0
           FROM tasks AS t
           WHERE t.agent_id = a.id
             AND t.started_at IS NOT NULL
             AND t.finished_at IS NOT NULL
       ) AS avg_run_time_s
FROM agents AS a
WHERE (
    SELECT AVG(unixepoch(t.finished_at) - unixepoch(t.started_at))
    FROM tasks AS t
    WHERE t.agent_id = a.id
      AND t.started_at IS NOT NULL
      AND t.finished_at IS NOT NULL
) > (
    SELECT AVG(unixepoch(finished_at) - unixepoch(started_at))
    FROM tasks
    WHERE started_at IS NOT NULL AND finished_at IS NOT NULL
)
ORDER BY a.id;

-- name: slower_than_fleet_join
-- One GROUP BY pass, joined to the fleet mean.
SELECT a.id AS agent_id,
       a.name,
       -- Tenths, exact half up (see fleet.sql).
       (20 * r.sum_s + r.n_runs) / (2 * r.n_runs) / 10.0
           AS avg_run_time_s
FROM agents AS a
INNER JOIN (
    SELECT agent_id,
           AVG(unixepoch(finished_at) - unixepoch(started_at))
               AS avg_run_time_s,
           SUM(unixepoch(finished_at) - unixepoch(started_at))
               AS sum_s,
           COUNT(*) AS n_runs
    FROM tasks
    WHERE started_at IS NOT NULL AND finished_at IS NOT NULL
    GROUP BY agent_id
) AS r ON r.agent_id = a.id
CROSS JOIN (
    SELECT AVG(unixepoch(finished_at) - unixepoch(started_at))
               AS fleet_avg_s
    FROM tasks
    WHERE started_at IS NOT NULL AND finished_at IS NOT NULL
) AS f
WHERE r.avg_run_time_s > f.fleet_avg_s
ORDER BY a.id;

-- name: offline_failures
-- Three tables: failed tasks within 15 min of going offline.
SELECT a.id AS agent_id,
       a.name,
       e.at AS offline_at,
       t.id AS task_id,
       t.created_at,
       t.status
FROM agents AS a
INNER JOIN events AS e
    ON e.agent_id = a.id
   AND e.kind = 'status_change'
   AND e.payload = 'offline'
INNER JOIN tasks AS t
    ON t.agent_id = a.id
   AND t.status = 'failed'
   AND unixepoch(t.created_at)
       BETWEEN unixepoch(e.at) AND unixepoch(e.at) + 900
ORDER BY e.at, t.id;
