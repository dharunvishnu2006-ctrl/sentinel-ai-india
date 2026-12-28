-- B4: values whose typeof() does not match their column.
-- SQLite stores 'seven' in an INTEGER column; PostgreSQL refuses.
-- One branch per column; a test checks every column is here.
-- want = the declared type; NULL is allowed where nullable.

-- name: typeof_mismatches
SELECT 'agents' AS tbl, 'id' AS col, rowid AS row_id,
       typeof(id) AS got, 'integer' AS want
FROM agents WHERE typeof(id) != 'integer'
UNION ALL
SELECT 'agents', 'name', rowid, typeof(name), 'text'
FROM agents WHERE typeof(name) != 'text'
UNION ALL
SELECT 'agents', 'kind', rowid, typeof(kind), 'text'
FROM agents WHERE typeof(kind) != 'text'
UNION ALL
SELECT 'agents', 'rack', rowid, typeof(rack), 'text'
FROM agents WHERE typeof(rack) != 'text'
UNION ALL
SELECT 'agents', 'supervisor_id', rowid, typeof(supervisor_id), 'integer'
FROM agents WHERE typeof(supervisor_id) NOT IN ('integer', 'null')
UNION ALL
SELECT 'agents', 'capabilities', rowid, typeof(capabilities), 'text'
FROM agents WHERE typeof(capabilities) != 'text'
UNION ALL
SELECT 'agents', 'created_at', rowid, typeof(created_at), 'text'
FROM agents WHERE typeof(created_at) != 'text'
UNION ALL
SELECT 'agents', 'region', rowid, typeof(region), 'text'
FROM agents WHERE typeof(region) NOT IN ('text', 'null')
UNION ALL
SELECT 'agents', 'name_clean', rowid, typeof(name_clean), 'text'
FROM agents WHERE typeof(name_clean) NOT IN ('text', 'null')
UNION ALL
SELECT 'agents', 'notes', rowid, typeof(notes), 'text'
FROM agents WHERE typeof(notes) NOT IN ('text', 'null')
UNION ALL
SELECT 'tasks', 'id', rowid, typeof(id), 'integer'
FROM tasks WHERE typeof(id) != 'integer'
UNION ALL
SELECT 'tasks', 'agent_id', rowid, typeof(agent_id), 'integer'
FROM tasks WHERE typeof(agent_id) != 'integer'
UNION ALL
SELECT 'tasks', 'urgency', rowid, typeof(urgency), 'integer'
FROM tasks WHERE typeof(urgency) != 'integer'
UNION ALL
SELECT 'tasks', 'name', rowid, typeof(name), 'text'
FROM tasks WHERE typeof(name) != 'text'
UNION ALL
SELECT 'tasks', 'status', rowid, typeof(status), 'text'
FROM tasks WHERE typeof(status) != 'text'
UNION ALL
SELECT 'tasks', 'created_at', rowid, typeof(created_at), 'text'
FROM tasks WHERE typeof(created_at) != 'text'
UNION ALL
SELECT 'tasks', 'started_at', rowid, typeof(started_at), 'text'
FROM tasks WHERE typeof(started_at) NOT IN ('text', 'null')
UNION ALL
SELECT 'tasks', 'finished_at', rowid, typeof(finished_at), 'text'
FROM tasks WHERE typeof(finished_at) NOT IN ('text', 'null')
UNION ALL
SELECT 'events', 'id', rowid, typeof(id), 'integer'
FROM events WHERE typeof(id) != 'integer'
UNION ALL
SELECT 'events', 'agent_id', rowid, typeof(agent_id), 'integer'
FROM events WHERE typeof(agent_id) != 'integer'
UNION ALL
SELECT 'events', 'kind', rowid, typeof(kind), 'text'
FROM events WHERE typeof(kind) != 'text'
UNION ALL
SELECT 'events', 'payload', rowid, typeof(payload), 'text'
FROM events WHERE typeof(payload) != 'text'
UNION ALL
SELECT 'events', 'at', rowid, typeof(at), 'text'
FROM events WHERE typeof(at) != 'text'
UNION ALL
SELECT 'incidents', 'id', rowid, typeof(id), 'integer'
FROM incidents WHERE typeof(id) != 'integer'
UNION ALL
SELECT 'incidents', 'agent_id', rowid, typeof(agent_id), 'integer'
FROM incidents WHERE typeof(agent_id) != 'integer'
UNION ALL
SELECT 'incidents', 'opened_at', rowid, typeof(opened_at), 'text'
FROM incidents WHERE typeof(opened_at) != 'text'
UNION ALL
SELECT 'incidents', 'severity', rowid, typeof(severity), 'integer'
FROM incidents WHERE typeof(severity) != 'integer'
UNION ALL
SELECT 'incidents', 'signals', rowid, typeof(signals), 'text'
FROM incidents WHERE typeof(signals) != 'text'
UNION ALL
SELECT 'incidents', 'notes', rowid, typeof(notes), 'text'
FROM incidents WHERE typeof(notes) != 'text'
UNION ALL
SELECT 'routing_log', 'task_id', rowid, typeof(task_id), 'integer'
FROM routing_log WHERE typeof(task_id) != 'integer'
UNION ALL
SELECT 'routing_log', 'agent_id', rowid, typeof(agent_id), 'integer'
FROM routing_log WHERE typeof(agent_id) != 'integer'
UNION ALL
SELECT 'routing_log', 'load', rowid, typeof(load), 'real'
FROM routing_log WHERE typeof(load) != 'real'
UNION ALL
SELECT 'routing_log', 'avg_ms', rowid, typeof(avg_ms), 'real'
FROM routing_log WHERE typeof(avg_ms) != 'real'
UNION ALL
SELECT 'routing_log', 'success_rate', rowid, typeof(success_rate), 'real'
FROM routing_log WHERE typeof(success_rate) != 'real'
UNION ALL
SELECT 'routing_log', 'cap_match', rowid, typeof(cap_match), 'integer'
FROM routing_log WHERE typeof(cap_match) != 'integer'
UNION ALL
SELECT 'routing_log', 'chosen_by', rowid, typeof(chosen_by), 'text'
FROM routing_log WHERE typeof(chosen_by) != 'text'
UNION ALL
SELECT 'routing_log', 'at', rowid, typeof(at), 'text'
FROM routing_log WHERE typeof(at) != 'text'
UNION ALL
SELECT 'agent_status_history', 'agent_id', rowid, typeof(agent_id),
       'integer'
FROM agent_status_history WHERE typeof(agent_id) != 'integer'
UNION ALL
SELECT 'agent_status_history', 'status', rowid, typeof(status), 'text'
FROM agent_status_history WHERE typeof(status) != 'text'
UNION ALL
SELECT 'agent_status_history', 'valid_from', rowid, typeof(valid_from),
       'text'
FROM agent_status_history WHERE typeof(valid_from) != 'text'
UNION ALL
SELECT 'agent_status_history', 'valid_to', rowid, typeof(valid_to),
       'text'
FROM agent_status_history WHERE typeof(valid_to) NOT IN ('text', 'null')
UNION ALL
SELECT 'agent_status_history', 'is_current', rowid, typeof(is_current),
       'integer'
FROM agent_status_history WHERE typeof(is_current) != 'integer'
UNION ALL
SELECT 'heartbeats', 'id', rowid, typeof(id), 'integer'
FROM heartbeats WHERE typeof(id) != 'integer'
UNION ALL
SELECT 'heartbeats', 'agent_id', rowid, typeof(agent_id), 'integer'
FROM heartbeats WHERE typeof(agent_id) != 'integer'
UNION ALL
SELECT 'heartbeats', 'at', rowid, typeof(at), 'text'
FROM heartbeats WHERE typeof(at) != 'text'
UNION ALL
SELECT 'fleet_meta', 'key', rowid, typeof(key), 'text'
FROM fleet_meta WHERE typeof(key) != 'text'
UNION ALL
SELECT 'fleet_meta', 'value', rowid, typeof(value), 'text'
FROM fleet_meta WHERE typeof(value) != 'text'
ORDER BY 1, 2, 3;
