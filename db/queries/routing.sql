-- B6: rows for the maths modules, read by src/routing_data.py.
-- No averages here: Python splits by time first, then averages,
-- so the held-out week can never reach a mean.

-- name: routing_rows
SELECT t.id AS task_id,
       t.agent_id,
       t.name,
       t.urgency,
       t.created_at,
       t.started_at,
       t.finished_at,
       r.load,
       r.avg_ms,
       r.success_rate,
       r.cap_match,
       unixepoch(t.started_at) - unixepoch(t.created_at) AS wait_s,
       unixepoch(t.finished_at) - unixepoch(t.started_at) AS run_s,
       unixepoch(t.finished_at) - unixepoch(t.created_at) AS lead_s
FROM tasks AS t
INNER JOIN routing_log AS r ON r.task_id = t.id
ORDER BY t.id;

-- name: agent_flags
SELECT id, kind, capabilities
FROM agents
ORDER BY id;
