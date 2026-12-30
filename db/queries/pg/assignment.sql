-- B5: assign one task, and check the load.

-- The row lock: a second assigner waits here.
-- name: pg_lock_task
SELECT id, agent_id, status
FROM tasks
WHERE id = :task_id
FOR UPDATE;

-- The trigger changes open_task_count, not this query.
-- name: pg_set_task_agent
UPDATE tasks
SET agent_id = :agent_id
WHERE id = :task_id;

-- name: pg_insert_assigned_event
INSERT INTO events (agent_id, kind, payload, at)
VALUES (:agent_id, 'task_assigned', :payload,
        CAST(:at AS TIMESTAMPTZ))
RETURNING id;

-- Agents whose stored load differs from a recount.
-- name: pg_open_task_count_errors
SELECT a.id, a.open_task_count, COUNT(t.id) AS counted
FROM agents AS a
LEFT JOIN tasks AS t
       ON t.agent_id = a.id AND t.status IN ('queued', 'running')
GROUP BY a.id, a.open_task_count
HAVING a.open_task_count <> COUNT(t.id)
ORDER BY a.id;

-- name: pg_open_task_count
SELECT open_task_count
FROM agents
WHERE id = :agent_id;

-- --- Demo, test and measuring tasks -----------------------------------
-- Each script owns one task name and cleans up by it.

-- name: pg_insert_unassigned_task
INSERT INTO tasks (agent_id, urgency, name, status, created_at)
VALUES (NULL, 3, :name, 'queued', CAST(:at AS TIMESTAMPTZ))
RETURNING id;

-- name: pg_delete_events_of_named_tasks
DELETE FROM events AS e
USING tasks AS t
WHERE t.name = :name
  AND e.kind = 'task_assigned'
  AND e.payload = 'task ' || t.id;

-- name: pg_delete_named_tasks
DELETE FROM tasks
WHERE name = :name;

-- name: pg_task_events
SELECT agent_id, payload, at
FROM events
WHERE kind = 'task_assigned' AND payload = :payload
ORDER BY at, id;

-- TRAP, scripts/lost_update.py only: reads without a lock.
-- name: pg_trap_read_task
SELECT id, agent_id, status
FROM tasks
WHERE id = :task_id;

-- name: pg_my_pid
SELECT pg_backend_pid() AS pid;

-- Connections now waiting for a lock that pid holds.
-- name: pg_blocked_by
SELECT COUNT(*) AS n
FROM pg_stat_activity
WHERE datname = current_database()
  AND CAST(:pid AS INTEGER) = ANY (pg_blocking_pids(pid));

-- Our triggers on tasks, by name.
-- name: pg_task_triggers
SELECT CAST(tgname AS TEXT) AS trigger_name
FROM pg_trigger
WHERE tgrelid = CAST('tasks' AS REGCLASS) AND NOT tgisinternal
ORDER BY trigger_name;

-- name: pg_task_functions
SELECT CAST(proname AS TEXT) AS function_name
FROM pg_proc
WHERE proname IN ('check_task_status', 'count_open_tasks')
ORDER BY function_name;

-- --- Tests only -------------------------------------------------------

-- name: pg_test_insert_task
INSERT INTO tasks (agent_id, urgency, name, status, created_at)
VALUES (:agent_id, 3, :name, :status, CAST(:at AS TIMESTAMPTZ))
RETURNING id;

-- name: pg_test_set_status
UPDATE tasks
SET status = :status
WHERE id = :task_id;

-- name: pg_test_total_load
SELECT SUM(open_task_count) AS n
FROM agents;
