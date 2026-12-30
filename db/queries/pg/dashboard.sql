-- B4: PostgreSQL overrides of dashboard queries.
-- Same names as db/queries/*.sql; src/queries.py swaps them.
-- unixepoch(a) - unixepoch(b) -> EXTRACT(EPOCH FROM a - b).
-- PostgreSQL has no ROUND(double, n): round numeric instead.
-- Casts use CAST(), never ::, so :name binding stays clear.

-- name: active_agents
SELECT id, name, kind, rack, supervisor_id
FROM agents
WHERE id IN (
    SELECT agent_id
    FROM agent_status_history
    WHERE is_current AND status = 'active'
)
ORDER BY id;

-- name: sla_grade_counts
SELECT CASE
           WHEN EXTRACT(EPOCH FROM finished_at - created_at) < 60
               THEN 'SLA_OK'
           WHEN EXTRACT(EPOCH FROM finished_at - created_at) < 300
               THEN 'SLA_WARN'
           WHEN EXTRACT(EPOCH FROM finished_at - created_at) <= 900
               THEN 'SLA_BREACH'
           ELSE 'SLA_CRITICAL'
       END AS sla_grade,
       COUNT(*) AS n_tasks
FROM tasks
WHERE finished_at IS NOT NULL
GROUP BY sla_grade
ORDER BY sla_grade;

-- name: breaches_by_hour
SELECT CAST(EXTRACT(HOUR FROM created_at AT TIME ZONE 'UTC')
            AS INTEGER) AS hour,
       COUNT(*) AS breaches
FROM tasks
WHERE finished_at IS NOT NULL
  AND EXTRACT(EPOCH FROM finished_at - created_at) >= 300
GROUP BY hour
ORDER BY hour;

-- name: slowest_10_named
SELECT a.id AS agent_id,
       a.name,
       COUNT(*) AS n_runs,
       ROUND(AVG(EXTRACT(EPOCH FROM t.finished_at - t.started_at)), 1)
           AS avg_run_time_s
FROM tasks AS t
INNER JOIN agents AS a ON a.id = t.agent_id
WHERE t.started_at IS NOT NULL AND t.finished_at IS NOT NULL
GROUP BY a.id, a.name
ORDER BY avg_run_time_s DESC, a.id
LIMIT 10;

-- name: queued_over_5_min_named
-- LEFT JOIN: B5 tasks may have no agent yet.
SELECT t.id,
       COALESCE(a.name, '(unassigned)') AS name,
       t.urgency,
       t.name AS task_name,
       t.created_at,
       CAST(EXTRACT(EPOCH FROM
            CAST(:now AS TIMESTAMPTZ) - t.created_at) AS INTEGER)
           AS queued_s
FROM tasks AS t
LEFT JOIN agents AS a ON a.id = t.agent_id
WHERE t.started_at IS NULL
  AND EXTRACT(EPOCH FROM CAST(:now AS TIMESTAMPTZ) - t.created_at) > 300
ORDER BY t.created_at, t.id;

-- name: leaderboard
-- DENSE_RANK, never ROW_NUMBER: tied agents share a place.
WITH agent_avg AS (
    SELECT agent_id,
           COUNT(*) AS n_runs,
           ROUND(AVG(EXTRACT(EPOCH FROM finished_at - started_at)), 1)
               AS avg_run_time_s
    FROM tasks
    WHERE started_at IS NOT NULL AND finished_at IS NOT NULL
    GROUP BY agent_id
)
SELECT DENSE_RANK() OVER (ORDER BY g.avg_run_time_s) AS place,
       g.agent_id,
       a.name,
       a.kind,
       g.n_runs,
       g.avg_run_time_s,
       CASE WHEN c.n = 1 THEN 0
            ELSE (200 * (RANK() OVER (ORDER BY g.avg_run_time_s) - 1)
                  + c.n - 1) / (2 * (c.n - 1))
       END AS slower_than_pct
FROM agent_avg AS g
INNER JOIN agents AS a ON a.id = g.agent_id
CROSS JOIN (SELECT COUNT(*) AS n FROM agent_avg) AS c
ORDER BY place, g.agent_id;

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
           CAST(EXTRACT(EPOCH FROM finished_at - started_at)
                AS INTEGER) AS run_time_s
    FROM tasks
    WHERE agent_id = :agent_id
      AND started_at IS NOT NULL
      AND finished_at IS NOT NULL
) AS runs
ORDER BY run_no;

-- name: degrading_agents
-- Last three runs each rose: prev3 < prev2 < prev1 < last.
WITH runs AS (
    SELECT id AS task_id,
           agent_id,
           finished_at,
           CAST(EXTRACT(EPOCH FROM finished_at - started_at)
                AS INTEGER) AS run_time_s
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

-- tsvector replaces FTS5; ts_rank: higher is better.
-- Same columns as the SQLite notes_fts.
-- name: notes_fts
SELECT i.id,
       i.agent_id,
       a.name_clean AS agent,
       i.opened_at,
       i.severity,
       i.notes,
       ts_rank(i.notes_tsv, plainto_tsquery('english', :q)) AS score
FROM incidents AS i
INNER JOIN agents AS a ON a.id = i.agent_id
WHERE i.notes_tsv @@ plainto_tsquery('english', :q)
ORDER BY score DESC, i.id
LIMIT :limit;

-- name: notes_fts_ids
SELECT id
FROM incidents
WHERE notes_tsv @@ plainto_tsquery('english', :q)
ORDER BY id;
