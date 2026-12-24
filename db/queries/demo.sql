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

-- B3 migration tests: a pre-Alembic, B2-shape file.

-- name: legacy_insert_agent
INSERT INTO agents
    (id, name, kind, rack, supervisor_id, capabilities, created_at)
VALUES
    (:id, :name, :kind, :rack, :supervisor_id, :capabilities,
     :created_at);

-- name: drop_alembic_version
DROP TABLE alembic_version;

-- name: agent_regions
SELECT id, rack, region, name_clean
FROM agents
ORDER BY id;
