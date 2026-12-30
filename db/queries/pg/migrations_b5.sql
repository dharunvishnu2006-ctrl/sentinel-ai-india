-- PostgreSQL revision SQL for v2 B5 (0004 and 0005).
-- 0001-0003 stay in migrations.sql, untouched.
-- Text is joined with ||: psycopg reads a percent sign
-- as a parameter marker.

-- pg_m0004: unassigned tasks and a load per agent.
-- name: pg_m0004_agent_nullable
ALTER TABLE tasks ALTER COLUMN agent_id DROP NOT NULL;

-- Only a queued task may wait without an agent.
-- name: pg_m0004_check_agent
ALTER TABLE tasks ADD CONSTRAINT tasks_agent_unless_queued
    CHECK (status = 'queued' OR agent_id IS NOT NULL);

-- name: pg_m0004_add_count
ALTER TABLE agents ADD COLUMN open_task_count INTEGER NOT NULL DEFAULT 0
    CONSTRAINT agents_open_task_count_min CHECK (open_task_count >= 0);

-- Open = has an agent, and queued or running.
-- name: pg_fill_open_task_count
UPDATE agents AS a
SET open_task_count = (
    SELECT COUNT(*)
    FROM tasks AS t
    WHERE t.agent_id = a.id AND t.status IN ('queued', 'running')
);

-- name: pg_m0004_drop_count
ALTER TABLE agents DROP COLUMN open_task_count;

-- name: pg_m0004_drop_check
ALTER TABLE tasks DROP CONSTRAINT tasks_agent_unless_queued;

-- Refused by PostgreSQL while unassigned tasks exist.
-- name: pg_m0004_agent_not_null
ALTER TABLE tasks ALTER COLUMN agent_id SET NOT NULL;

-- pg_m0005: status rules and the load, kept by triggers.
-- name: pg_m0005_fn_status
CREATE OR REPLACE FUNCTION check_task_status() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF (OLD.status = 'queued' AND NEW.status = 'running')
       OR (OLD.status = 'running' AND NEW.status IN ('done', 'failed'))
    THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION USING
        ERRCODE = 'check_violation',
        MESSAGE = 'task ' || OLD.id || ': status cannot go from '
                  || OLD.status || ' to ' || NEW.status,
        HINT = 'Allowed: queued -> running, running -> done or failed.';
END;
$$;

-- name: pg_m0005_trg_status
CREATE TRIGGER tasks_status_rules
    BEFORE UPDATE OF status ON tasks
    FOR EACH ROW
    WHEN (OLD.status IS DISTINCT FROM NEW.status)
    EXECUTE FUNCTION check_task_status();

-- Move one open task from its old agent to its new one.
-- Both agent rows are locked in id order: no deadlock
-- between two opposite moves.
-- name: pg_m0005_fn_count
CREATE OR REPLACE FUNCTION count_open_tasks() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    old_agent INTEGER;
    new_agent INTEGER;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        IF OLD.status IN ('queued', 'running') THEN
            old_agent := OLD.agent_id;
        END IF;
    END IF;
    IF TG_OP <> 'DELETE' THEN
        IF NEW.status IN ('queued', 'running') THEN
            new_agent := NEW.agent_id;
        END IF;
    END IF;
    IF old_agent IS NOT DISTINCT FROM new_agent THEN
        RETURN NULL;
    END IF;
    PERFORM a.id
    FROM agents AS a
    WHERE a.id IN (old_agent, new_agent)
    ORDER BY a.id
    FOR NO KEY UPDATE;
    UPDATE agents
    SET open_task_count = open_task_count
        + CASE WHEN id = new_agent THEN 1 ELSE -1 END
    WHERE id IN (old_agent, new_agent);
    RETURN NULL;
END;
$$;

-- WHEN skips finished rows, so bulk copies stay quick.
-- name: pg_m0005_trg_insert
CREATE TRIGGER tasks_count_insert
    AFTER INSERT ON tasks
    FOR EACH ROW
    WHEN (NEW.agent_id IS NOT NULL
          AND NEW.status IN ('queued', 'running'))
    EXECUTE FUNCTION count_open_tasks();

-- name: pg_m0005_trg_update
CREATE TRIGGER tasks_count_update
    AFTER UPDATE OF status, agent_id ON tasks
    FOR EACH ROW
    WHEN (OLD.status IS DISTINCT FROM NEW.status
          OR OLD.agent_id IS DISTINCT FROM NEW.agent_id)
    EXECUTE FUNCTION count_open_tasks();

-- name: pg_m0005_trg_delete
CREATE TRIGGER tasks_count_delete
    AFTER DELETE ON tasks
    FOR EACH ROW
    WHEN (OLD.agent_id IS NOT NULL
          AND OLD.status IN ('queued', 'running'))
    EXECUTE FUNCTION count_open_tasks();

-- name: pg_m0005_drop_trg_status
DROP TRIGGER IF EXISTS tasks_status_rules ON tasks;

-- name: pg_m0005_drop_trg_insert
DROP TRIGGER IF EXISTS tasks_count_insert ON tasks;

-- name: pg_m0005_drop_trg_update
DROP TRIGGER IF EXISTS tasks_count_update ON tasks;

-- name: pg_m0005_drop_trg_delete
DROP TRIGGER IF EXISTS tasks_count_delete ON tasks;

-- name: pg_m0005_drop_fn_status
DROP FUNCTION IF EXISTS check_task_status();

-- name: pg_m0005_drop_fn_count
DROP FUNCTION IF EXISTS count_open_tasks();
