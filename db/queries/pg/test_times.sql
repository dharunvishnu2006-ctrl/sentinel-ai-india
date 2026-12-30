-- name: pg_test_set_times
UPDATE tasks
SET started_at = :started_at,
    finished_at = :finished_at
WHERE id = :task_id;