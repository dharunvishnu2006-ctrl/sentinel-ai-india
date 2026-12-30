-- name: pg_m0006_fn_task_times
CREATE OR REPLACE FUNCTION check_task_times()
RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.finished_at IS NOT NULL
       AND NEW.started_at IS NOT NULL
       AND NEW.finished_at < NEW.started_at
    THEN
        RAISE EXCEPTION USING
            ERRCODE = 'check_violation',
            MESSAGE = 'task ' || NEW.id ||
                      ': finished_at cannot be before started_at',
            HINT = 'finished_at must be greater than or equal to started_at.';
    END IF;

    RETURN NEW;
END;
$$;

-- name: pg_m0006_trg_task_times
CREATE TRIGGER tasks_time_rules
    BEFORE INSERT OR UPDATE OF started_at, finished_at
    ON tasks
    FOR EACH ROW
    EXECUTE FUNCTION check_task_times();

-- name: pg_m0006_drop_trg_task_times
DROP TRIGGER IF EXISTS tasks_time_rules ON tasks;

-- name: pg_m0006_drop_fn_task_times
DROP FUNCTION IF EXISTS check_task_times();