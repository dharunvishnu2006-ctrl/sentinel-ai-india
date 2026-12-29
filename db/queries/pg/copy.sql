-- B4: write the SQLite fleet into PostgreSQL.
-- Python converts times, flags, UUIDs and JSON first;
-- a value PostgreSQL cannot type aborts the whole copy.

-- Empty every fleet table; ids restart.
-- task_logs (0002) references tasks, so it goes too.
-- name: pg_truncate_fleet
TRUNCATE task_logs, routing_log, agent_status_history, heartbeats,
         fleet_meta, incidents, events, tasks, agents
RESTART IDENTITY;

-- name: pg_insert_agents
INSERT INTO agents
    (id, name, kind, rack, supervisor_id, capabilities, created_at,
     region, name_clean, notes)
VALUES
    (:id, :name, :kind, :rack, :supervisor_id,
     CAST(:capabilities AS JSONB), :created_at,
     :region, :name_clean, :notes);

-- name: pg_insert_tasks
INSERT INTO tasks
    (id, agent_id, urgency, name, status, created_at, started_at,
     finished_at)
VALUES
    (:id, :agent_id, :urgency, :name, :status, :created_at,
     :started_at, :finished_at);

-- name: pg_insert_events
INSERT INTO events (id, agent_id, kind, payload, at)
VALUES (:id, :agent_id, :kind, :payload, :at);

-- name: pg_insert_incidents
INSERT INTO incidents
    (id, agent_id, opened_at, severity, signals, notes)
VALUES (:id, :agent_id, :opened_at, :severity, :signals, :notes);

-- name: pg_insert_routing_log
INSERT INTO routing_log
    (task_id, agent_id, load, avg_ms, success_rate, cap_match,
     chosen_by, at)
VALUES
    (:task_id, :agent_id, :load, :avg_ms, :success_rate, :cap_match,
     :chosen_by, :at);

-- name: pg_insert_agent_status_history
INSERT INTO agent_status_history
    (agent_id, status, valid_from, valid_to, is_current)
VALUES (:agent_id, :status, :valid_from, :valid_to, :is_current);

-- name: pg_insert_heartbeats
INSERT INTO heartbeats (id, agent_id, at)
VALUES (:id, :agent_id, :at);

-- name: pg_insert_fleet_meta
INSERT INTO fleet_meta (key, value)
VALUES (:key, :value);

-- Next generated id = MAX(id) + 1.
-- name: pg_reset_seq_agents
SELECT setval(pg_get_serial_sequence('agents', 'id'),
              COALESCE(MAX(id), 0) + 1, false) AS next_id
FROM agents;

-- name: pg_reset_seq_tasks
SELECT setval(pg_get_serial_sequence('tasks', 'id'),
              COALESCE(MAX(id), 0) + 1, false) AS next_id
FROM tasks;

-- name: pg_reset_seq_incidents
SELECT setval(pg_get_serial_sequence('incidents', 'id'),
              COALESCE(MAX(id), 0) + 1, false) AS next_id
FROM incidents;

-- name: pg_reset_seq_heartbeats
SELECT setval(pg_get_serial_sequence('heartbeats', 'id'),
              COALESCE(MAX(id), 0) + 1, false) AS next_id
FROM heartbeats;

-- Rebuild task_logs from the copied tasks.
-- Same rule as revision 0002's fill.
-- name: pg_fill_task_logs
INSERT INTO task_logs (task_id, agent_id, status, at)
SELECT id, agent_id, 'queued', created_at
FROM tasks
UNION ALL
SELECT id, agent_id, 'running', started_at
FROM tasks
WHERE started_at IS NOT NULL
UNION ALL
SELECT id, agent_id, status, finished_at
FROM tasks
WHERE finished_at IS NOT NULL;

-- Rows task_logs must hold for these tasks.
-- name: pg_expected_task_logs
SELECT COUNT(*)
       + COUNT(started_at)
       + COUNT(finished_at) AS n
FROM tasks;

-- name: pg_count_task_logs
SELECT COUNT(*) AS n FROM task_logs;
