-- B2 step 2: CTEs and the recursive delegation chain.
-- Chain depth limit is 10: a supervisor cycle stops there.

-- name: overloaded_agents
WITH overloaded AS (
    SELECT agent_id, COUNT(*) AS n_tasks
    FROM tasks
    GROUP BY agent_id
    HAVING COUNT(*) > 20
)
SELECT a.id AS agent_id, a.name, o.n_tasks
FROM overloaded AS o
INNER JOIN agents AS a ON a.id = o.agent_id
ORDER BY o.n_tasks DESC, a.id;

-- name: slower_than_fleet_cte
-- slower_than_fleet_correlated, rewritten as named steps.
WITH runs AS (
    SELECT agent_id,
           unixepoch(finished_at) - unixepoch(started_at) AS run_time_s
    FROM tasks
    WHERE started_at IS NOT NULL AND finished_at IS NOT NULL
),
per_agent AS (
    SELECT agent_id,
           AVG(run_time_s) AS avg_run_time_s,
           SUM(run_time_s) AS sum_s,
           COUNT(*) AS n_runs
    FROM runs
    GROUP BY agent_id
),
fleet AS (
    SELECT AVG(run_time_s) AS fleet_avg_s
    FROM runs
)
SELECT a.id AS agent_id,
       a.name,
       -- Tenths, exact half up (see fleet.sql).
       (20 * p.sum_s + p.n_runs) / (2 * p.n_runs) / 10.0
           AS avg_run_time_s
FROM per_agent AS p
INNER JOIN agents AS a ON a.id = p.agent_id
CROSS JOIN fleet AS f
WHERE p.avg_run_time_s > f.fleet_avg_s
ORDER BY a.id;

-- name: delegation_chain
-- Walk upward; depth 0 is the agent itself.
WITH RECURSIVE chain (agent_id, name, supervisor_id, depth) AS (
    SELECT id, name, supervisor_id, 0
    FROM agents
    WHERE id = :agent_id
    UNION ALL
    SELECT a.id, a.name, a.supervisor_id, c.depth + 1
    FROM chain AS c
    INNER JOIN agents AS a ON a.id = c.supervisor_id
    WHERE c.depth < 10
)
SELECT c.depth,
       c.agent_id,
       c.name,
       c.supervisor_id,
       s.name AS supervisor_name
FROM chain AS c
LEFT JOIN agents AS s ON s.id = c.supervisor_id
ORDER BY c.depth;

-- name: supervisor_of
-- One level at a time, for the Python loop.
SELECT id, name, supervisor_id
FROM agents
WHERE id = :agent_id;

-- name: set_supervisor
-- Test helper: lets a test close a cycle.
UPDATE agents
SET supervisor_id = :supervisor_id
WHERE id = :agent_id;
