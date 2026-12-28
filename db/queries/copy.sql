-- B4: read every fleet table for the PostgreSQL copy.
-- Each copy_* has a pg_insert_* twin in db/queries/pg/copy.sql.

-- name: copy_agents
SELECT id, name, kind, rack, supervisor_id, capabilities, created_at,
       region, name_clean, notes
FROM agents
ORDER BY id;

-- name: copy_tasks
SELECT id, agent_id, urgency, name, status, created_at, started_at,
       finished_at
FROM tasks
ORDER BY id;

-- name: copy_events
SELECT id, agent_id, kind, payload, at
FROM events
ORDER BY id;

-- name: copy_incidents
SELECT id, agent_id, opened_at, severity, signals, notes
FROM incidents
ORDER BY id;

-- name: copy_routing_log
SELECT task_id, agent_id, load, avg_ms, success_rate, cap_match,
       chosen_by, at
FROM routing_log
ORDER BY task_id;

-- name: copy_agent_status_history
SELECT agent_id, status, valid_from, valid_to, is_current
FROM agent_status_history
ORDER BY agent_id, valid_from;

-- name: copy_heartbeats
SELECT id, agent_id, at
FROM heartbeats
ORDER BY id;

-- name: copy_fleet_meta
SELECT key, value
FROM fleet_meta
ORDER BY key;

-- name: count_fleet_meta
SELECT COUNT(*) AS n FROM fleet_meta;
