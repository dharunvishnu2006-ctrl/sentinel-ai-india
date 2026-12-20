-- name: insert_agent
INSERT INTO agents
    (id, name, kind, rack, supervisor_id, capabilities, created_at)
VALUES
    (:id, :name, :kind, :rack, :supervisor_id, :capabilities,
     :created_at);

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
