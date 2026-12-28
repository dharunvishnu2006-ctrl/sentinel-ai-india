-- B4: PostgreSQL-only checks and lookups.

-- 'on' for a superuser; we refuse to run then.
-- name: pg_is_superuser
SELECT current_setting('is_superuser');

-- name: pg_current_role
SELECT current_user AS role_name,
       current_setting('is_superuser') AS is_superuser;

-- JSONB containment: agents holding one capability.
-- cap is a JSON array text, e.g. '["triage"]'.
-- name: pg_agents_with_capability
SELECT id, name, kind, capabilities
FROM agents
WHERE capabilities @> CAST(:cap AS JSONB)
ORDER BY id;

-- name: pg_insert_heartbeat_returning
INSERT INTO heartbeats (agent_id, at)
VALUES (:agent_id, :at)
RETURNING id;

-- Heartbeats from ids the fleet does not know.
-- name: pg_unknown_heartbeat_ids
SELECT DISTINCT h.agent_id
FROM heartbeats AS h
LEFT JOIN agents AS a ON a.id = h.agent_id
WHERE a.id IS NULL
ORDER BY h.agent_id;

-- name: pg_first_current_status
SELECT agent_id, valid_from
FROM agent_status_history
WHERE is_current
ORDER BY agent_id
LIMIT 1;

-- name: pg_insert_current_status
INSERT INTO agent_status_history
    (agent_id, status, valid_from, valid_to, is_current)
VALUES (:agent_id, 'active', :valid_from, NULL, true);

-- name: pg_column_types
SELECT column_name, data_type
FROM information_schema.columns
WHERE table_schema = current_schema() AND table_name = :table_name
ORDER BY ordinal_position;

-- Tables left in our schema, Alembic's excluded.
-- name: pg_fleet_tables
SELECT table_name
FROM information_schema.tables
WHERE table_schema = current_schema()
  AND table_type = 'BASE TABLE'
  AND table_name <> 'alembic_version'
ORDER BY table_name;
