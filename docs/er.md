# Sentinel AI India - fleet ER diagram (v2 B1 + B2 + B3)

The fleet memory lives in `data/fleet.db`. It is git-ignored, and the
app builds it at start. The v1.1 tables stay in `data/sentinel.db`.

## Entities

```
agents
  PK id
     name            UNIQUE, raw text (messy spacing and capitals kept)
     kind            scanner | profiler | router | responder | auditor
     rack            rack-01 .. rack-20
  FK supervisor_id   -> agents.id, NULL for the top of the tree
     capabilities    comma-separated text
     created_at
     region          B3: north | south | east | west, from rack
     name_clean      B3: TRIM + LOWER + collapsed spaces, NOT unique

tasks
  PK id
  FK agent_id        -> agents.id
     urgency         1..5
     name
     status          queued | running | done | failed
     created_at
     started_at      NULL while queued
     finished_at     NULL while queued or running

events
  PK id
  FK agent_id        -> agents.id
     kind, payload, at

incidents
  PK id
  FK agent_id        -> agents.id
     opened_at, severity (1..4), signals (3-5 yes/no), notes

routing_log
  PK,FK task_id      -> tasks.id    (one routing decision per task)
  FK agent_id        -> agents.id
     load, avg_ms, success_rate, cap_match (0/1), chosen_by, at

agent_status_history                 (SCD Type 2)
  PK (agent_id, valid_from)
  FK agent_id        -> agents.id
     status          active | degraded | offline
     valid_to        NULL on the current row
     is_current      1 on exactly one row per agent (partial unique index)

heartbeats                           (B2, raw wire ingest)
  PK id
     agent_id        NO foreign key: unknown senders are kept
     at

fleet_meta                           (B2, seed bookkeeping)
  PK key             e.g. seed_version
     value

incident_notes_fts                   (B3, FTS5 virtual table)
     notes           content = incidents, rowid = incidents.id
                     tokenize = porter unicode61
                     filled by 'rebuild'; no triggers until B5

alembic_version                      (B3, Alembic bookkeeping)
     version_num     head = 0004
```

## Relationships

```
agents 1 ──< 0..n agents                 (supervisor_id: a tree)
agents 1 ──< 0..n tasks
agents 1 ──< 0..n events
agents 1 ──< 0..n incidents
agents 1 ──< 1..n agent_status_history
tasks  1 ──  0..1 routing_log
agents 1 ──< 0..n routing_log
agents 0..1 ··· 0..n heartbeats        (by value, not enforced)
incidents 1 ··· 0..1 incident_notes_fts (rowid, rebuilt on demand)
```

## Normal form

- Every non-key column depends on the key, the whole key, and only the
  key. An agent's rack and kind are stored once, in `agents`, and never
  copied into `tasks` or `incidents`.
- `routing_log.load`, `avg_ms`, `success_rate` and `cap_match` are
  snapshots taken at decision time. They are facts about that decision,
  not copies of a live agent value.
- Known limit: `agents.capabilities` and `incidents.signals` are lists
  stored as text. That keeps B1 small. Splitting them into child tables
  is left for a later batch.

## Rules the schema enforces

- `PRAGMA foreign_keys = ON` runs on every connection (`src/db.py`).
  Deleting an agent that still has tasks fails.
- Status is history: `src/status.py` closes the current row and inserts
  a new one. It never updates a status value.
- `heartbeats.agent_id` is deliberately not a foreign key. A heartbeat
  from an unknown agent is a fact worth seeing (B2's FULL OUTER JOIN
  finds it); a foreign key would reject it at the door.
- `fleet_meta.seed_version` says which seed built the file. B1 files
  have no row and count as version 1. `ensure_fleet_db` rebuilds the
  generated fleet in one transaction when the version is old.
- Schema changes are Alembic revisions (`migrations/versions/`):
  0001 the B1 + B2 base, 0002 `agents.region`, 0003
  `agents.name_clean` + index, 0004 the FTS table. `db/schema.sql`
  mirrors head, and a test compares the two.
- `name_clean` is indexed but not unique: clashes are reported by
  `duplicate_clean_names`, never refused.
- Timestamps are UTC text, `YYYY-MM-DD HH:MM:SS`, so `unixepoch()`
  gives exact whole-second differences.
