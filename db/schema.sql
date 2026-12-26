-- Fleet memory for v2 (B1 + B2 + B3). See docs/er.md.
-- Mirrors Alembic head (migrations/); a test checks it.
-- New columns go last, as ALTER TABLE adds them.
-- Times are UTC text: YYYY-MM-DD HH:MM:SS.

CREATE TABLE IF NOT EXISTS agents (
    id            INTEGER PRIMARY KEY,
    name          TEXT NOT NULL UNIQUE,
    kind          TEXT NOT NULL CHECK (kind IN (
                      'scanner', 'profiler', 'router',
                      'responder', 'auditor')),
    rack          TEXT NOT NULL,
    supervisor_id INTEGER NULL REFERENCES agents (id),
    capabilities  TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    region        TEXT NULL,
    name_clean    TEXT NULL,
    notes         TEXT NULL
);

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

CREATE TABLE IF NOT EXISTS events (
    id       INTEGER PRIMARY KEY,
    agent_id INTEGER NOT NULL REFERENCES agents (id),
    kind     TEXT NOT NULL,
    payload  TEXT NOT NULL,
    at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS incidents (
    id        INTEGER PRIMARY KEY,
    agent_id  INTEGER NOT NULL REFERENCES agents (id),
    opened_at TEXT NOT NULL,
    severity  INTEGER NOT NULL CHECK (severity BETWEEN 1 AND 4),
    signals   TEXT NOT NULL,
    notes     TEXT NOT NULL
);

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

CREATE TABLE IF NOT EXISTS agent_status_history (
    agent_id   INTEGER NOT NULL REFERENCES agents (id),
    status     TEXT NOT NULL CHECK (status IN (
                   'active', 'degraded', 'offline')),
    valid_from TEXT NOT NULL,
    valid_to   TEXT NULL,
    is_current INTEGER NOT NULL CHECK (is_current IN (0, 1)),
    PRIMARY KEY (agent_id, valid_from)
);

-- Raw wire ingest: no FK, unknown ids kept.
CREATE TABLE IF NOT EXISTS heartbeats (
    id       INTEGER PRIMARY KEY,
    agent_id INTEGER NOT NULL,
    at       TEXT NOT NULL
);

-- Seed bookkeeping, e.g. seed_version.
CREATE TABLE IF NOT EXISTS fleet_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS one_current_status
    ON agent_status_history (agent_id) WHERE is_current = 1;

CREATE INDEX IF NOT EXISTS tasks_agent ON tasks (agent_id);
CREATE INDEX IF NOT EXISTS tasks_created ON tasks (created_at);
CREATE INDEX IF NOT EXISTS tasks_status ON tasks (status);
CREATE INDEX IF NOT EXISTS events_agent ON events (agent_id);
CREATE INDEX IF NOT EXISTS incidents_agent ON incidents (agent_id);
CREATE INDEX IF NOT EXISTS routing_agent ON routing_log (agent_id);
CREATE INDEX IF NOT EXISTS agents_supervisor ON agents (supervisor_id);
CREATE INDEX IF NOT EXISTS heartbeats_agent_at
    ON heartbeats (agent_id, at);

-- B3: not UNIQUE; clashes are reported.
CREATE INDEX IF NOT EXISTS agents_name_clean ON agents (name_clean);

-- B3: full-text index over incident notes.
-- No triggers until B5: filled by 'rebuild'.
CREATE VIRTUAL TABLE IF NOT EXISTS incident_notes_fts USING fts5(
    notes,
    content = 'incidents',
    content_rowid = 'id',
    tokenize = 'porter unicode61'
);
