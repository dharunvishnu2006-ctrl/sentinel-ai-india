-- Alembic revision SQL. Run by migrations/versions/*.py.
-- 0001 is frozen: the B1 + B2 schema as of v2-B2.
-- Never edit 0001; add a new revision instead.

-- name: m0001_table_agents
CREATE TABLE IF NOT EXISTS agents (
    id            INTEGER PRIMARY KEY,
    name          TEXT NOT NULL UNIQUE,
    kind          TEXT NOT NULL CHECK (kind IN (
                      'scanner', 'profiler', 'router',
                      'responder', 'auditor')),
    rack          TEXT NOT NULL,
    supervisor_id INTEGER NULL REFERENCES agents (id),
    capabilities  TEXT NOT NULL,
    created_at    TEXT NOT NULL
);

-- name: m0001_table_tasks
CREATE TABLE IF NOT EXISTS tasks (
    id          INTEGER PRIMARY KEY,
    agent_id    INTEGER NOT NULL REFERENCES agents (id),
    urgency     INTEGER NOT NULL CHECK (urgency BETWEEN 1 AND 5),
    name        TEXT NOT NULL,
    status      TEXT NOT NULL CHECK (status IN (
                    'queued', 'running', 'done', 'failed')),
    created_at  TEXT NOT NULL,
    started_at  TEXT NULL,
    finished_at TEXT NULL
);

-- name: m0001_table_events
CREATE TABLE IF NOT EXISTS events (
    id       INTEGER PRIMARY KEY,
    agent_id INTEGER NOT NULL REFERENCES agents (id),
    kind     TEXT NOT NULL,
    payload  TEXT NOT NULL,
    at       TEXT NOT NULL
);

-- name: m0001_table_incidents
CREATE TABLE IF NOT EXISTS incidents (
    id        INTEGER PRIMARY KEY,
    agent_id  INTEGER NOT NULL REFERENCES agents (id),
    opened_at TEXT NOT NULL,
    severity  INTEGER NOT NULL CHECK (severity BETWEEN 1 AND 4),
    signals   TEXT NOT NULL,
    notes     TEXT NOT NULL
);

-- name: m0001_table_routing_log
CREATE TABLE IF NOT EXISTS routing_log (
    task_id      INTEGER PRIMARY KEY REFERENCES tasks (id),
    agent_id     INTEGER NOT NULL REFERENCES agents (id),
    load         REAL NOT NULL,
    avg_ms       REAL NOT NULL,
    success_rate REAL NOT NULL,
    cap_match    INTEGER NOT NULL CHECK (cap_match IN (0, 1)),
    chosen_by    TEXT NOT NULL,
    at           TEXT NOT NULL
);

-- name: m0001_table_agent_status_history
CREATE TABLE IF NOT EXISTS agent_status_history (
    agent_id   INTEGER NOT NULL REFERENCES agents (id),
    status     TEXT NOT NULL CHECK (status IN (
                   'active', 'degraded', 'offline')),
    valid_from TEXT NOT NULL,
    valid_to   TEXT NULL,
    is_current INTEGER NOT NULL CHECK (is_current IN (0, 1)),
    PRIMARY KEY (agent_id, valid_from)
);

-- name: m0001_table_heartbeats
CREATE TABLE IF NOT EXISTS heartbeats (
    id       INTEGER PRIMARY KEY,
    agent_id INTEGER NOT NULL,
    at       TEXT NOT NULL
);

-- name: m0001_table_fleet_meta
CREATE TABLE IF NOT EXISTS fleet_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- name: m0001_index_one_current_status
CREATE UNIQUE INDEX IF NOT EXISTS one_current_status
    ON agent_status_history (agent_id) WHERE is_current = 1;

-- name: m0001_index_tasks_agent
CREATE INDEX IF NOT EXISTS tasks_agent ON tasks (agent_id);

-- name: m0001_index_tasks_created
CREATE INDEX IF NOT EXISTS tasks_created ON tasks (created_at);

-- name: m0001_index_tasks_status
CREATE INDEX IF NOT EXISTS tasks_status ON tasks (status);

-- name: m0001_index_events_agent
CREATE INDEX IF NOT EXISTS events_agent ON events (agent_id);

-- name: m0001_index_incidents_agent
CREATE INDEX IF NOT EXISTS incidents_agent ON incidents (agent_id);

-- name: m0001_index_routing_agent
CREATE INDEX IF NOT EXISTS routing_agent ON routing_log (agent_id);

-- name: m0001_index_agents_supervisor
CREATE INDEX IF NOT EXISTS agents_supervisor ON agents (supervisor_id);

-- name: m0001_index_heartbeats_agent_at
CREATE INDEX IF NOT EXISTS heartbeats_agent_at
    ON heartbeats (agent_id, at);

-- name: m0001_drop_routing_log
DROP TABLE IF EXISTS routing_log;

-- name: m0001_drop_agent_status_history
DROP TABLE IF EXISTS agent_status_history;

-- name: m0001_drop_heartbeats
DROP TABLE IF EXISTS heartbeats;

-- name: m0001_drop_fleet_meta
DROP TABLE IF EXISTS fleet_meta;

-- name: m0001_drop_incidents
DROP TABLE IF EXISTS incidents;

-- name: m0001_drop_events
DROP TABLE IF EXISTS events;

-- name: m0001_drop_tasks
DROP TABLE IF EXISTS tasks;

-- name: m0001_drop_agents
DROP TABLE IF EXISTS agents;

-- name: m0002_add_region
ALTER TABLE agents ADD COLUMN region TEXT NULL;

-- name: m0002_drop_region
ALTER TABLE agents DROP COLUMN region;

-- name: m0003_add_name_clean
ALTER TABLE agents ADD COLUMN name_clean TEXT NULL;

-- Same expression as insert_agent.
-- name: m0003_fill_name_clean
UPDATE agents
SET name_clean = LOWER(TRIM(REPLACE(REPLACE(REPLACE(
    name, '  ', ' '), '  ', ' '), '  ', ' ')));

-- Not UNIQUE: clashes are reported, not refused.
-- name: m0003_index_name_clean
CREATE INDEX IF NOT EXISTS agents_name_clean ON agents (name_clean);

-- name: m0003_drop_index_name_clean
DROP INDEX IF EXISTS agents_name_clean;

-- name: m0003_drop_name_clean
ALTER TABLE agents DROP COLUMN name_clean;

-- name: m0005_add_notes
ALTER TABLE agents ADD COLUMN notes TEXT NULL;

-- name: m0005_drop_notes
ALTER TABLE agents DROP COLUMN notes;
