-- Teaching queries for the B1 checks. Not used by the app.
-- finished_neq_null is wrong on purpose: x != NULL is never true.

-- name: finished_neq_null
SELECT COUNT(*) AS n FROM tasks WHERE finished_at != NULL;

-- name: finished_is_null
SELECT COUNT(*) AS n FROM tasks WHERE finished_at IS NULL;

-- name: first_n_tasks
SELECT id, agent_id, status, created_at, finished_at
FROM tasks
ORDER BY id
LIMIT :n;

-- name: first_n_tasks_where_status
SELECT id, agent_id, status, created_at, finished_at
FROM (
    SELECT id, agent_id, status, created_at, finished_at
    FROM tasks
    ORDER BY id
    LIMIT :n
)
WHERE status = :status
ORDER BY id;

-- name: delete_agent
DELETE FROM agents WHERE id = :id;

-- B2 upgrade tests: turn a file back into B1 shape.

-- name: drop_heartbeats
DROP TABLE heartbeats;

-- name: drop_fleet_meta
DROP TABLE fleet_meta;
