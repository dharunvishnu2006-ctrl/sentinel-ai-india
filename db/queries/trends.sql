-- B2 step 4: trends with window functions.
-- A run's order is (finished_at, id): id breaks equal times.
-- Two queries are TRAPS, kept on purpose and used only by tests:
--   lag_without_order        LAG with no ORDER BY in OVER
--   last_value_default_frame LAST_VALUE with the default frame

-- name: run_lag
SELECT task_id,
       finished_at,
       run_time_s,
       LAG(run_time_s) OVER (
           PARTITION BY agent_id
           ORDER BY finished_at, task_id
       ) AS prev_run_time_s
FROM (
    SELECT id AS task_id,
           agent_id,
           finished_at,
           unixepoch(finished_at) - unixepoch(started_at) AS run_time_s
    FROM tasks
    WHERE agent_id = :agent_id
      AND started_at IS NOT NULL
      AND finished_at IS NOT NULL
)
ORDER BY finished_at, task_id;

-- name: lag_without_order
-- TRAP: no ORDER BY, so "previous" is whatever came first.
SELECT task_id,
       finished_at,
       run_time_s,
       LAG(run_time_s) OVER (PARTITION BY agent_id) AS prev_run_time_s
FROM (
    SELECT id AS task_id,
           agent_id,
           finished_at,
           unixepoch(finished_at) - unixepoch(started_at) AS run_time_s
    FROM tasks
    WHERE agent_id = :agent_id
      AND started_at IS NOT NULL
      AND finished_at IS NOT NULL
)
ORDER BY finished_at, task_id;

-- name: degrading_agents
-- Last three runs each rose: prev3 < prev2 < prev1 < last.
WITH runs AS (
    SELECT id AS task_id,
           agent_id,
           finished_at,
           unixepoch(finished_at) - unixepoch(started_at) AS run_time_s
    FROM tasks
    WHERE started_at IS NOT NULL AND finished_at IS NOT NULL
),
lagged AS (
    SELECT agent_id,
           run_time_s,
           LAG(run_time_s, 1) OVER (
               PARTITION BY agent_id ORDER BY finished_at, task_id
           ) AS prev1,
           LAG(run_time_s, 2) OVER (
               PARTITION BY agent_id ORDER BY finished_at, task_id
           ) AS prev2,
           LAG(run_time_s, 3) OVER (
               PARTITION BY agent_id ORDER BY finished_at, task_id
           ) AS prev3,
           ROW_NUMBER() OVER (
               PARTITION BY agent_id
               ORDER BY finished_at DESC, task_id DESC
           ) AS from_end
    FROM runs
)
SELECT l.agent_id,
       a.name,
       l.prev3,
       l.prev2,
       l.prev1,
       l.run_time_s AS last_run_time_s
FROM lagged AS l
INNER JOIN agents AS a ON a.id = l.agent_id
WHERE l.from_end = 1
  AND l.prev3 < l.prev2
  AND l.prev2 < l.prev1
  AND l.prev1 < l.run_time_s
ORDER BY l.agent_id;

-- name: baseline_first_value
-- Compare every run with the agent's first.
SELECT task_id,
       finished_at,
       run_time_s,
       FIRST_VALUE(run_time_s) OVER (
           ORDER BY finished_at, task_id
       ) AS baseline_s,
       run_time_s - FIRST_VALUE(run_time_s) OVER (
           ORDER BY finished_at, task_id
       ) AS vs_baseline_s
FROM (
    SELECT id AS task_id,
           finished_at,
           unixepoch(finished_at) - unixepoch(started_at) AS run_time_s
    FROM tasks
    WHERE agent_id = :agent_id
      AND started_at IS NOT NULL
      AND finished_at IS NOT NULL
)
ORDER BY finished_at, task_id;

-- name: last_value_default_frame
-- TRAP: the default frame ends at the current row, so
-- LAST_VALUE just returns the current run, not the latest.
SELECT task_id,
       run_time_s,
       LAST_VALUE(run_time_s) OVER (
           ORDER BY finished_at, task_id
       ) AS last_run_time_s
FROM (
    SELECT id AS task_id,
           finished_at,
           unixepoch(finished_at) - unixepoch(started_at) AS run_time_s
    FROM tasks
    WHERE agent_id = :agent_id
      AND started_at IS NOT NULL
      AND finished_at IS NOT NULL
)
ORDER BY finished_at, task_id;

-- name: last_value_full_frame
-- Correct: the frame covers the whole partition.
SELECT task_id,
       run_time_s,
       LAST_VALUE(run_time_s) OVER (
           ORDER BY finished_at, task_id
           ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING
       ) AS last_run_time_s
FROM (
    SELECT id AS task_id,
           finished_at,
           unixepoch(finished_at) - unixepoch(started_at) AS run_time_s
    FROM tasks
    WHERE agent_id = :agent_id
      AND started_at IS NOT NULL
      AND finished_at IS NOT NULL
)
ORDER BY finished_at, task_id;

-- name: moving_avg_7
-- Mean of this run and up to six before.
SELECT ROW_NUMBER() OVER (ORDER BY finished_at, task_id) AS run_no,
       task_id,
       finished_at,
       run_time_s,
       ROUND(AVG(run_time_s) OVER (
           ORDER BY finished_at, task_id
           ROWS BETWEEN 6 PRECEDING AND CURRENT ROW
       ), 1) AS moving_avg_7_s
FROM (
    SELECT id AS task_id,
           finished_at,
           unixepoch(finished_at) - unixepoch(started_at) AS run_time_s
    FROM tasks
    WHERE agent_id = :agent_id
      AND started_at IS NOT NULL
      AND finished_at IS NOT NULL
)
ORDER BY run_no;

-- name: running_total_tasks
-- Tasks created per day, plus the running total.
SELECT day,
       n_tasks,
       SUM(n_tasks) OVER (
           ORDER BY day
           ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
       ) AS running_total
FROM (
    SELECT date(created_at) AS day, COUNT(*) AS n_tasks
    FROM tasks
    GROUP BY day
)
ORDER BY day;

-- name: agents_with_min_runs
-- Agents the degrading rule can judge.
SELECT COUNT(*) AS n
FROM (
    SELECT agent_id
    FROM tasks
    WHERE started_at IS NOT NULL AND finished_at IS NOT NULL
    GROUP BY agent_id
    HAVING COUNT(*) >= :min_runs
);
