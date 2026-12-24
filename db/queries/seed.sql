-- B3: name_clean = TRIM, LOWER, collapse spaces.
-- Three REPLACE passes collapse runs up to 8 spaces.
-- name: insert_agent
INSERT INTO agents
    (id, name, kind, rack, supervisor_id, capabilities, created_at,
     name_clean)
VALUES
    (:id, :name, :kind, :rack, :supervisor_id, :capabilities,
     :created_at,
     LOWER(TRIM(REPLACE(REPLACE(REPLACE(
         :name, '  ', ' '), '  ', ' '), '  ', ' '))));

-- Five racks per region, from the rack number.
-- Shared by the seed and revision 0002.
-- name: fill_region
UPDATE agents
SET region = CASE
    WHEN CAST(SUBSTR(rack, 6) AS INTEGER) <= 5 THEN 'north'
    WHEN CAST(SUBSTR(rack, 6) AS INTEGER) <= 10 THEN 'south'
    WHEN CAST(SUBSTR(rack, 6) AS INTEGER) <= 15 THEN 'east'
    ELSE 'west'
END;

-- name: insert_task
INSERT INTO tasks
    (id, agent_id, urgency, name, status, created_at, started_at,
     finished_at)
VALUES
    (:id, :agent_id, :urgency, :name, :status, :created_at,
     :started_at, :finished_at);

-- name: insert_routing
INSERT INTO routing_log
    (task_id, agent_id, load, avg_ms, success_rate, cap_match,
     chosen_by, at)
VALUES
    (:task_id, :agent_id, :load, :avg_ms, :success_rate, :cap_match,
     :chosen_by, :at);

-- name: insert_incident
INSERT INTO incidents
    (agent_id, opened_at, severity, signals, notes)
VALUES (:agent_id, :opened_at, :severity, :signals, :notes);

-- name: insert_event
INSERT INTO events (agent_id, kind, payload, at)
VALUES (:agent_id, :kind, :payload, :at);

-- name: insert_heartbeat
INSERT INTO heartbeats (agent_id, at)
VALUES (:agent_id, :at);

-- name: get_seed_version
SELECT value
FROM fleet_meta
WHERE key = 'seed_version';

-- name: set_seed_version
INSERT INTO fleet_meta (key, value)
VALUES ('seed_version', :version)
ON CONFLICT (key) DO UPDATE SET value = excluded.value;

-- Clear the generated fleet, FK-safe order.

-- name: clear_routing_log
DELETE FROM routing_log;

-- name: clear_tasks
DELETE FROM tasks;

-- name: clear_incidents
DELETE FROM incidents;

-- name: clear_events
DELETE FROM events;

-- name: clear_status_history
DELETE FROM agent_status_history;

-- name: clear_heartbeats
DELETE FROM heartbeats;

-- name: clear_agents
DELETE FROM agents;

-- name: count_heartbeats
SELECT COUNT(*) AS n FROM heartbeats;

-- name: count_agents
SELECT COUNT(*) AS n FROM agents;

-- name: count_tasks
SELECT COUNT(*) AS n FROM tasks;

-- name: count_events
SELECT COUNT(*) AS n FROM events;

-- name: count_incidents
SELECT COUNT(*) AS n FROM incidents;

-- name: count_routing_log
SELECT COUNT(*) AS n FROM routing_log;

-- name: count_status_history
SELECT COUNT(*) AS n FROM agent_status_history;

-- name: task_rows_in_order
SELECT id, agent_id, urgency, name, status, created_at, started_at,
       finished_at
FROM tasks
ORDER BY id;
