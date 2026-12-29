-- B4 Part B: queries for scripts/measure_b4.py only.
-- Candidate indexes are named b4_try_*; scratch tables
-- are TEMP (gone at disconnect) or dropped at the end.

-- Joined to a dashboard query loaded by name.
-- name: pg_explain_analyze
EXPLAIN (ANALYZE, BUFFERS)

-- Fresh statistics and visibility maps first.
-- name: pg_vacuum_analyze_tasks
VACUUM ANALYZE tasks;

-- name: pg_vacuum_analyze_agents
VACUUM ANALYZE agents;

-- name: pg_vacuum_analyze_task_logs
VACUUM ANALYZE task_logs;

-- name: pg_analyze_tasks
ANALYZE tasks;

-- Diagnostic only: would the index help if chosen?
-- name: pg_b4_seqscan_off
SET enable_seqscan = off;

-- name: pg_b4_seqscan_reset
RESET enable_seqscan;

-- name: pg_server_version
SELECT current_setting('server_version') AS version;

-- name: pg_alembic_revision
SELECT version_num FROM alembic_version;

-- name: pg_index_size
SELECT pg_relation_size(CAST(:index_name AS REGCLASS)) AS bytes;

-- --- Candidate indexes, one at a time --------------------------------

-- Leaderboard covering index (design.md Later list).
-- name: pg_b4_try_create_agent_cover
CREATE INDEX IF NOT EXISTS b4_try_agent_cover
    ON tasks (agent_id) INCLUDE (started_at, finished_at);

-- name: pg_b4_try_drop_agent_cover
DROP INDEX IF EXISTS b4_try_agent_cover;

-- Rows per agent in run order, for the LAG windows.
-- name: pg_b4_try_create_agent_finished
CREATE INDEX IF NOT EXISTS b4_try_agent_finished
    ON tasks (agent_id, finished_at, id) INCLUDE (started_at);

-- name: pg_b4_try_drop_agent_finished
DROP INDEX IF EXISTS b4_try_agent_finished;

-- Both SLA times inside the index.
-- name: pg_b4_try_create_finished_cover
CREATE INDEX IF NOT EXISTS b4_try_finished_cover
    ON tasks (finished_at) INCLUDE (created_at);

-- name: pg_b4_try_drop_finished_cover
DROP INDEX IF EXISTS b4_try_finished_cover;

-- The composite from item 11, tried on the dashboard too.
-- name: pg_b4_try_create_agent_created
CREATE INDEX IF NOT EXISTS b4_try_agent_created
    ON tasks (agent_id, created_at);

-- name: pg_b4_try_drop_agent_created
DROP INDEX IF EXISTS b4_try_agent_created;

-- --- Composite (agent_id, created_at) on a TEMP copy -----------------
-- The copy has only the composite, so tasks_created
-- cannot stand in for it.

-- name: pg_b4_comp_create
CREATE TEMP TABLE IF NOT EXISTS b4_comp_tasks AS
SELECT id, agent_id, urgency, name, status,
       created_at, started_at, finished_at
FROM tasks;

-- name: pg_b4_comp_index
CREATE INDEX IF NOT EXISTS b4_comp_agent_created
    ON b4_comp_tasks (agent_id, created_at);

-- name: pg_b4_comp_analyze
ANALYZE b4_comp_tasks;

-- name: pg_b4_comp_by_agent
EXPLAIN (ANALYZE, BUFFERS)
SELECT id, name, status
FROM b4_comp_tasks
WHERE agent_id = :agent_id;

-- name: pg_b4_comp_by_created
EXPLAIN (ANALYZE, BUFFERS)
SELECT id, name, status
FROM b4_comp_tasks
WHERE created_at >= CAST(:start AS TIMESTAMPTZ)
  AND created_at < CAST(:stop AS TIMESTAMPTZ);

-- name: pg_b4_comp_drop
DROP TABLE IF EXISTS b4_comp_tasks;

-- --- 10,000 inserts, with and without the new indexes ----------------
-- Scratch copy of tasks with the 0001 indexes only.

-- name: pg_b4_ins_create
CREATE TEMP TABLE IF NOT EXISTS b4_ins_tasks (
    id          INTEGER NOT NULL,
    agent_id    INTEGER NOT NULL,
    urgency     INTEGER NOT NULL,
    name        TEXT NOT NULL,
    status      TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL,
    started_at  TIMESTAMPTZ NULL,
    finished_at TIMESTAMPTZ NULL
);

-- The three 0001 indexes on tasks.
-- name: pg_b4_ins_index_agent
CREATE INDEX IF NOT EXISTS b4_ins_agent ON b4_ins_tasks (agent_id);

-- name: pg_b4_ins_index_created
CREATE INDEX IF NOT EXISTS b4_ins_created ON b4_ins_tasks (created_at);

-- name: pg_b4_ins_index_status
CREATE INDEX IF NOT EXISTS b4_ins_status ON b4_ins_tasks (status);

-- Each candidate, defined as its b4_try_* is.
-- name: pg_b4_ins_index_agent_cover
CREATE INDEX IF NOT EXISTS b4_ins_agent_cover
    ON b4_ins_tasks (agent_id) INCLUDE (started_at, finished_at);

-- name: pg_b4_ins_index_agent_finished
CREATE INDEX IF NOT EXISTS b4_ins_agent_finished
    ON b4_ins_tasks (agent_id, finished_at, id) INCLUDE (started_at);

-- name: pg_b4_ins_index_finished_cover
CREATE INDEX IF NOT EXISTS b4_ins_finished_cover
    ON b4_ins_tasks (finished_at) INCLUDE (created_at);

-- name: pg_b4_ins_index_agent_created
CREATE INDEX IF NOT EXISTS b4_ins_agent_created
    ON b4_ins_tasks (agent_id, created_at);

-- name: pg_b4_ins_drop_new
DROP INDEX IF EXISTS b4_ins_agent_cover, b4_ins_agent_finished,
    b4_ins_finished_cover, b4_ins_agent_created;

-- name: pg_b4_ins_empty
TRUNCATE b4_ins_tasks;

-- One statement: the time is the heap plus every index.
-- name: pg_b4_ins_rows
INSERT INTO b4_ins_tasks
    (id, agent_id, urgency, name, status,
     created_at, started_at, finished_at)
SELECT id, agent_id, urgency, name, status,
       created_at, started_at, finished_at
FROM tasks
ORDER BY id
LIMIT :n;

-- name: pg_b4_ins_drop
DROP TABLE IF EXISTS b4_ins_tasks;

-- --- JSONB containment and GIN ---------------------------------------

-- name: pg_b4_gin_small_create
CREATE TEMP TABLE IF NOT EXISTS b4_gin_small AS
SELECT id, capabilities
FROM agents;

-- name: pg_b4_gin_small_index
CREATE INDEX IF NOT EXISTS b4_gin_small_caps
    ON b4_gin_small USING GIN (capabilities);

-- name: pg_b4_gin_small_analyze
ANALYZE b4_gin_small;

-- name: pg_b4_gin_small_explain
EXPLAIN (ANALYZE, BUFFERS)
SELECT id
FROM b4_gin_small
WHERE capabilities @> CAST(:cap AS JSONB);

-- name: pg_b4_gin_big_create
CREATE TEMP TABLE IF NOT EXISTS b4_gin_big (
    id           INTEGER NOT NULL,
    capabilities JSONB NOT NULL
);

-- Row g takes the capabilities of agent number g mod n.
-- name: pg_b4_gin_big_fill
INSERT INTO b4_gin_big (id, capabilities)
WITH numbered AS (
    SELECT ROW_NUMBER() OVER (ORDER BY id) - 1 AS k, capabilities
    FROM agents
),
fleet AS (
    SELECT COUNT(*) AS n FROM agents
)
SELECT g AS id, nb.capabilities
FROM generate_series(1, :rows) AS g
CROSS JOIN fleet AS f
INNER JOIN numbered AS nb ON nb.k = g % f.n;

-- name: pg_b4_gin_big_index
CREATE INDEX IF NOT EXISTS b4_gin_big_caps
    ON b4_gin_big USING GIN (capabilities);

-- name: pg_b4_gin_big_drop_index
DROP INDEX IF EXISTS b4_gin_big_caps;

-- name: pg_b4_gin_big_analyze
ANALYZE b4_gin_big;

-- name: pg_b4_gin_big_explain
EXPLAIN (ANALYZE, BUFFERS)
SELECT id
FROM b4_gin_big
WHERE capabilities @> CAST(:cap AS JSONB);

-- name: pg_b4_gin_drop_small
DROP TABLE IF EXISTS b4_gin_small;

-- name: pg_b4_gin_drop_big
DROP TABLE IF EXISTS b4_gin_big;

-- --- VACUUM ANALYZE on a TEMP copy -----------------------------------
-- Autovacuum never touches TEMP tables, so "before"
-- really has no statistics and no visibility map.

-- name: pg_b4_vac_create
CREATE TEMP TABLE IF NOT EXISTS b4_vac_tasks AS
SELECT id, agent_id, started_at, finished_at
FROM tasks;

-- name: pg_b4_vac_index
CREATE INDEX IF NOT EXISTS b4_vac_agent_cover
    ON b4_vac_tasks (agent_id) INCLUDE (started_at, finished_at);

-- name: pg_b4_vac_run
VACUUM ANALYZE b4_vac_tasks;

-- One agent's runs: all columns are in the index.
-- name: pg_b4_vac_explain
EXPLAIN (ANALYZE, BUFFERS)
SELECT COUNT(*) AS n_runs,
       AVG(EXTRACT(EPOCH FROM finished_at - started_at)) AS avg_s
FROM b4_vac_tasks
WHERE agent_id = :agent_id
  AND started_at IS NOT NULL
  AND finished_at IS NOT NULL;

-- name: pg_b4_vac_drop
DROP TABLE IF EXISTS b4_vac_tasks;
