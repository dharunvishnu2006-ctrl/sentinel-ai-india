# Sentinel AI India — design.md

## 1. Problem
v1 shipped in three days with 5 features and 5 tests, using only 26
of its 133 assigned roadmap steps. v1.1 audits that gap and closes
it — every step from 1 to 133 is now genuinely built, not just
assigned.

## 2. Requirements — measured
- Task validation: reject urgency outside 1-5 (C1, proven live with
  a real Pydantic ValidationError)
- Structured logging: JSON, trace_id per task, child loggers per
  module (C2)
- Log injection defence: \n/\r rejected via regex allow-list (C2,
  proven live — a forged log line attempt was blocked)
- Agent hierarchy: BaseAgent + 2 children, polymorphism proven with
  a third agent type added with zero loop changes (C4)
- Generator vs list: 65.48 MB vs 0.16 MB peak memory on 1M lines,
  ~400x difference (C5)
- Atomic writes: proven safe under a simulated mid-write crash (C5)
- CPU-bound: multiprocess ~1.9x faster than sequential; threaded
  gave no improvement, confirming the GIL (C6)
- I/O-bound: threaded/async ~45x faster than sequential (C6)
- cProfile found UUID generation, not Pydantic validation, as the
  real bottleneck in add_task() (C6)
- NumPy vs loop: ~10-20x speedup on a 1M-value average (C7)
- HTTP timeout: explicit 5s vs an unreliable OS-level default of
  ~21s (C9)
- Test suite: 18 tests, ~4.4s, network-free via mocking (C10, C11)

## 3. Data Model
Task and Event are Pydantic models (src/models.py) — urgency
constrained to 1-5, status/kind constrained to fixed literal sets,
timestamps required to be timezone-aware.

## 4. Interfaces
- Agent.receive() — validates every inbound message, returns None
  and logs a warning on rejection
- Orchestrator.add_task() — validates urgency before the heap ever
  sees it
- get_cloudshield_status() / get_autopilot_status() — HTTP GET with
  timeout, retry with jitter, graceful degradation, 30s cache

## 5. Trade-offs
- Heap tie-breaker: gave up direct trace_id/task comparison (which
  risked type errors) for an itertools counter, gaining
  deterministic FIFO ordering among equal-urgency tasks.
- Retry + jitter: gave up faster failure detection for resilience —
  desynchronized retries avoid hammering a struggling service.
- Generator over list: gave up random access and multi-pass
  iteration (a generator is exhausted after one pass) for a ~400x
  reduction in peak memory.
- Mocked HTTP tests: gave up live API verification for speed and
  reliability — the suite runs in seconds and never depends on
  whether CloudShield happens to be running.

## 6. Known Limits
- Everything is in memory — a restart loses all agent and task
  state (v2 adds a database).
- Home and Evolution pages are still stub pages; their real content
  is built in C14.
- Sentinel's Flask API has no authentication on /status — anyone
  who can reach the port can call it.
- Priority queue is not persisted; Streamlit re-running the script
  can duplicate task creation (observed directly in C2's logs).
- export_history() writes tasks in heap-priority order, not
  insertion order — a known display inconsistency.
- Retries cannot fix a genuinely down API; they only smooth over
  brief transient failures.
- Mocked tests verify our own logic correctly but cannot catch
  changes in the real CloudShield/AutoPilot API contracts.

## v2 B1 — Fleet memory (SQLite)

Schema: `db/schema.sql`, ER diagram: `docs/er.md`. The fleet lives in
`data/fleet.db` (git-ignored). The app builds it at start through
`ensure_fleet_db()`. The v1.1 tables stay in `data/sentinel.db`, which
is unchanged (sha256 e7151fee…bc38e before and after B1).

### Two duration measures

| Name | Definition | Used by |
|---|---|---|
| `lead_time_s` | `created_at` → `finished_at`, queue wait included | SLA grade, breaches by hour, the ~3% breach tuning |
| `run_time_s` | `started_at` → `finished_at`, time on the agent | slowest 10, per-agent average and max run time |

Both are `unixepoch(b) - unixepoch(a)`, exact whole seconds.
`julianday` was rejected because its floating-point arithmetic can turn
60 s into 59.99999 s, which lands on the wrong side of a grade
boundary. Grades: SLA_OK < 60 s, SLA_WARN < 300 s, otherwise
SLA_BREACH. Only finished tasks are graded, failed ones included.

### Measured (seed 2026)

- Standard fleet (`python scripts/seed_fleet.py`): 200 agents,
  10,092 tasks, 10,092 routing_log rows, 2,000 incidents, 1,209
  status-history rows, 1,209 events. File size 2,813,952 bytes. Seed
  time 0.57 s.
- SLA on lead_time_s: 6,803 OK, 2,988 WARN, 295 BREACH. Breach rate
  2.92%, tuned with `RUN_SIGMA = 1.35`. Sweep: 1.25 → 2.29%,
  1.30 → 2.62%, 1.35 → 2.92%, 1.40 → 3.26%.
- 193 of 200 agents were active at the anchor time 2026-12-14 00:00 UTC
  in B1. Since B2 (seed version 2) the fleet has 206 agents: 6 idle
  recruits, each given an explicit current status of 'active'. So the
  Fleet page "Active agents" card now shows 199 of 206; events and
  status-history rows are 1,215. Tasks and every SLA number below are
  unchanged (the task stream is byte-identical). 6 tasks are still open, and all 6 have been queued over 5 minutes
  (the stall in the final 45 minutes).
- Large fleet (`--large`): 100,682 tasks, 50,000 incidents, 2,153
  status-history rows. File size 30,584,832 bytes. Seed time 5.36 s.
  Breach rate 2.47%, lower because its 60 rack outages produce more
  fast failures.
- Python filter vs SQL WHERE, 10,000 rows, `status = 'failed'`, median
  of 50 runs: Python 12.86 ms, WHERE 2.09 ms, so WHERE is 6.1x faster.
  Both keep 135 rows.
- Spec checks: deleting agent 1 (it has tasks) raises IntegrityError
  "FOREIGN KEY constraint failed". `status_at` two hours ago returns the
  old status ("active"; "offline" now). `finished_at != NULL` returns 0
  rows; `IS NULL` returns 6 (the open tasks).

### Trade-offs

- Separate `fleet.db`: the demo builds its own data and the tracked v1.1
  database never changes. The cost is two database files.
- Status as SCD Type 2: full history and point-in-time questions, at the
  cost of one extra row per change. The rule "never update the status
  value" is held by `src/status.py`, by a test that traces the SQL, and
  by a partial unique index (one current row per agent). The trigger
  that would also block it waits for Batch 5.
- B1 queries kept to one table plus subqueries, with agent names joined
  in Python. Since B2 the Fleet page uses `slowest_10_named` and
  `queued_over_5_min_named`, so names come from a SQL JOIN.

### Known limits

- `agents.capabilities` and `incidents.signals` are lists stored as
  text, not child tables.
- Messy agent names (spaces, capitals) are stored raw and shown raw.
- Black (88) re-joins lines wrapped at 76. B1 code avoids this with
  magic trailing commas and shorter expressions; the repo-wide setting
  is still open (see Later).

## v2 B2 — Reading across tables

Queries: `db/queries/joins.sql`, `chains.sql`, `ranking.sql`,
`trends.sql`. Page: Fleet Insights (`views/insights.py`, loaders in
`src/insights_data.py`). Timings: `python scripts/measure_b2.py`.

### Data added (seed version 2)

- `fleet_meta.seed_version = 2`. A B1 file has no row and counts as 1.
  `ensure_fleet_db` sees the old version, clears the generated tables
  and reseeds inside one transaction, and logs
  `fleet db fleet.db rebuilt: seed version 1 -> 2`. Both local files
  were upgraded this way, with no file deleted. A failed rebuild rolls
  back to the old fleet (tested).
- B2 rows come from a second stream, `default_rng(SEED + 1)`, drawn
  after every B1 draw, so B1's tasks are byte-identical.
- 6 recruits (ids 201-206), created in the last 5 days, no tasks, all
  'active'. They are the idle agents.
- `heartbeats`: one beat per agent every 10 minutes over the last 2
  hours. 4 agents never beat, agents in an ongoing outage stop at its
  start, and ids 901-903 are unknown senders. Standard fleet: 2,409
  beats; 6 agents with no heartbeat (26, 37, 42, 117, 144, 170); 3
  unknown senders. File size 2,985,984 bytes (B1: 2,813,952).
- Large fleet: 206 agents, 100,682 tasks, 2,159 status rows, 2,389
  beats, 7 agents with no heartbeat. File size 30,756,864 bytes.

### Measured (seed 2026, median of 20 runs)

| Check | Standard | Large |
|---|---|---|
| agents INNER JOIN tasks rows | 10,092 | 100,682 |
| agents LEFT JOIN tasks rows | 10,098 | 100,688 |
| difference = idle agents | 6 = 6 | 6 = 6 |
| agents slower than the fleet average | 67 | 76 |
| agents with > 20 tasks (CTE) | 161 | 200 |
| failed tasks within 15 min of going offline | 3 | 37 |
| degrading agents (last 3 runs each rose) | 6 | 4 |
| ranked agents / distinct places / agents sharing a place | 200 / 173 / 27 | 200 / 169 / 31 |
| deepest delegation chain | 2 | 2 |

Timings on the large fleet:

| Comparison | Time | Note |
|---|---|---|
| INNER vs LEFT count | 3.52 / 3.21 ms | standard: 0.38 / 0.38 ms |
| slower than fleet: correlated / JOIN / CTE | 359.12 / 263.18 / 264.32 ms | same 76 agents each |
| all 206 chains: recursive CTE / Python loop | 8.35 / 16.12 ms | 206 vs 588 queries, 1.9x |
| leaderboard: SQL DENSE_RANK / fetch + Python sort | 242.14 / 107.51 ms | same places for all 200 |

### Findings

- SQL ranking was slower than Python here (0.5x). The plan is `SCAN
  tasks USING INDEX tasks_agent`: SQLite walks the agent index to skip
  the GROUP BY sort, then reads 100,627 table rows in random order.
  The same GROUP BY with `NOT INDEXED` (a full scan plus a temp B-tree)
  took 70.0 ms against 240.8 ms. The correlated and JOIN forms pay the
  same cost. Not fixed in B2; see Later.
- Python's `round()` rounds half to even, SQLite's `ROUND` rounds half
  away from zero. Agent 169 on the large fleet averages exactly 32.25 s:
  SQLite shows 32.3, Python showed 32.2, and that one place shifted 117
  dense places below it. The Python side now uses
  `Decimal.quantize(ROUND_HALF_UP)`, and the two agree.
- Correction (v2 B4): this holds only when the average is stored
  exactly, like 32.25. Agent 67 averages 228.45 s, which SQLite stores
  as 228.4499..., so its ROUND showed 228.4 where half up gives 228.5.
  The B4 parity test with PostgreSQL found it. Since B4 every average
  is rounded in whole numbers, (20 * SUM + COUNT) / (2 * COUNT) / 10.0,
  and both databases show 228.5.
- The recursive chain costs one query per agent; the loop costs one
  per level. The tree is only 3 levels deep, so the gain is 2.0x; it
  grows with depth.

### Trade-offs

- Heartbeats have no foreign key. Unknown senders are stored and shown
  (FULL OUTER JOIN), at the cost of the database not guarding that
  column.
- The leaderboard uses DENSE_RANK on the shown value, `ROUND(avg, 1)`,
  so agents that look tied are tied. ROW_NUMBER would split a tie by
  chance. "Slower than N% of the fleet" is
  `ROUND(100 * PERCENT_RANK())` ascending: fastest 0, slowest 100.
  Agents with no finished run are not ranked.
  Since v2 B4, "Slower than %" is worked out in whole numbers from
  RANK() - 1 and the agent count: the float ROUND showed 57 where 58
  is right.
- The recursive chain uses UNION ALL plus `depth < 10`. On a supervisor
  cycle it stops at depth 10 (11 rows) instead of looping forever.
- `trends.sql` keeps two labelled traps for the tests:
  `lag_without_order` (no ORDER BY, so the wrong "previous" run) and
  `last_value_default_frame` (the default frame ends at the current
  row, so LAST_VALUE returns the current run). The correct forms sit
  next to them. A test checks that every other OVER has an ORDER BY.
- A rebuild discards the old generated fleet. That is fine because the
  data is synthetic. Rebuild uses the size passed to `ensure_fleet_db`
  ("large" only through `scripts/seed_fleet.py --large`).

### Known limits

- The degrading rule (the last 3 runs each slower, so the latest 4
  runs strictly rise) trips by chance. Four distinct run times have
  4! = 24 orders and only one rises all the way, so an agent with 4 or
  more finished runs is flagged with probability 1/24 even when nothing
  is wrong. Standard fleet: 199 agents qualify, so about 8 false flags
  are expected; the rule flagged 6. Large fleet: 200 qualify (about 8
  expected), 4 flagged. Equal run times never count as a rise, which
  lowers the rate a little. The page shows only the count ("N agents
  flagged by the rule, not diagnosed") and a caption with this rate,
  computed from the database. A statistical check arrives in S26.
- Agents with no finished run are not ranked on the leaderboard and
  have no trend line. 

## v2 B3 — Text, Python and safety

Queries: `db/queries/text.sql`, `migrations.sql`, `schema_info.sql`,
`safety.sql`. Data access: `src/db.py`. Migrations: `alembic.ini`,
`migrations/versions/0001-0005`. Page: the Fleet page's 5th panel,
"Search incident notes". Numbers: `python scripts/measure_b3.py`.
Packages added: SQLAlchemy 2.1.10, alembic 1.20.1, Mako 1.4.3 (pulled
in by alembic).

### The data-access rule

| Job | Tool | Where |
|---|---|---|
| Create and update rows | ORM (`Agent`, `Task`, `Event`, `Incident`) | `add_agent`, `session_scope` |
| Reports with optional filters | SQLAlchemy Core | `list_tasks(agent, status, since)` |
| The one hand-tuned query | raw SQL, `?` parameters | `notes_fts` (FTS5 MATCH, bm25) |
| Everything else already written | named SQL files | `src.queries.run` / `src.db.execute` |

- Every value is bound. `list_tasks` sends one statement with `?` in
  it, whatever the filter text is (tested with `x' OR '1'='1`).
- One session per request: `session_scope` commits, rolls back on
  error, and closes in `finally`. After an error the session holds no
  transaction and no objects (tested).
- The seed still uses `executemany` through named SQL. Bulk inserting
  50,000 incidents is faster there, and the seed is not an app
  request.
- Revisions run named SQL from `db/queries/migrations.sql`, not
  `op.create_table`, so all SQL stays in `db/queries/`.

### Data added (seed version 3, text only)

- No new random draws and no new rows: 206 agents, 10,092 tasks and
  2,000 incidents as before. SLA counts are unchanged (6,803 OK, 2,988
  WARN, 295 breach or worse), and 199 of 206 agents are active.
- Two of the 7 note texts were reworded: "Latency spike on queue" →
  "Upstream timeout on queue", and "Restarted by supervisor" → "Health
  check failed, restarted".
- 3 of the 8 messy agents now carry a mangled copy of a tidy
  same-kind neighbour's name. These are the duplicates to find.
- The 6 recruits are named like `cloudshield-agent v2.3`. One is messy
  (`CloudShield-Agent  v2.4`).
- `agents.region` comes from the rack number (racks 1-5 north, 6-10
  south, 11-15 east, 16-20 west). One SQL statement, `fill_region`,
  does this for the seed and for revision 0002, so a downgrade plus
  upgrade gets the regions back.
- Both local files were migrated in place and rebuilt by seed version
  (2 -> 3). No file was deleted.

### Measured (seed 2026, my run, 24 Dec 2026)

Names (standard fleet):

| Check | Result |
|---|---|
| groups sharing a cleaned name | 3: ids 18+23 `router-018`, 28+33 `router-028`, 1+6 `scanner-001` |
| raw spellings | `ROUTER-018`, `'router-028  '`, `'  scanner-001'` |
| versions read by SUBSTR/INSTR/REPLACE | 6: v2.3, v1.4, v2.4, v1.10, v3.0, v0.9 |

Search, large fleet, 50,000 notes, median of 20 runs:

| Query | Time | Rows | Plan |
|---|---|---|---|
| `LIKE '%timeout%'` | 20.44 ms | 7,028 | `SCAN incidents` |
| FTS `timeout`, all rows, joined, bm25-sorted | 28.30 ms | 7,028 | `SCAN incident_notes_fts VIRTUAL TABLE INDEX 0:M1` + `USE TEMP B-TREE FOR ORDER BY` |
| FTS `timeout`, ids only | 4.12 ms | 7,028 | MATCH alone: no join, no rank |
| FTS `timeout`, top 20 (the page) | 12.32 ms | 20 | as above, LIMIT 20 |
| `LIKE '%failed%'` | 19.23 ms | 7,218 | `SCAN incidents` |
| FTS `failing` (stems to "fail") | 27.99 ms all / 4.21 ms ids / 12.42 ms top 20 | 7,218 | as above |
| `LIKE '%failing%'` | - | 0 | no stemming |

- LIKE and FTS return the same incident ids for both words.
- FTS index rows = incidents = 50,000. One `'rebuild'` takes 69.5 ms on
  the large fleet (median of 5).
- Standard fleet: 261 notes match `timeout` and 258 match `failing`.

N+1, touching `agent.tasks` for 100 agents (5,185 tasks, standard
fleet):

| Loading | Statements | Time |
|---|---|---|
| lazy (default) | 101 | 79.13 ms |
| `joinedload` | 1 | 72.38 ms |
| `selectinload` | 2 | 43.31 ms |

Files: standard 3,084,288 bytes (B2: 2,985,984); large 31,899,648 bytes
(B2: 30,756,864).

### Findings

- The index lookup is 5.0x faster than the LIKE scan, and the page's
  top-20 query is 1.7x faster. The full ranked result is 0.7x, slower
  than LIKE: these words match 1 note in 7, and scoring plus sorting
  7,028 rows costs more than scanning 50,000 short notes. FTS pays off
  for selective words and for a LIMIT; that is why the page asks for 20.
  The real gain here is stemming: 'failing' finds the 'failed' notes,
  LIKE finds none.
- `joinedload` sends 1 statement but repeats each agent's columns once
  per task (5,185 wide rows). `selectinload` sends 2 statements and was
  the fastest (43.31 ms against 72.38 ms). On a local SQLite file each
  extra statement is nearly free; over a network (B4) the 101 round
  trips cost far more.
- Synthetic notes repeat only 7 strings, so bm25 ranking cannot be
  judged on this data.
- Version strings must not be sorted as text: as text, `v1.10` comes
  before `v1.4`.


### Trade-offs

- `name_clean` sits beside the raw `name` and is NOT unique. A clash is
  reported for a human, never refused (tested: both inserts succeed and
  both show in `duplicate_clean_names`). Raw names stay as evidence.
- Revision 0001 is the frozen B1 + B2 schema with `IF NOT EXISTS`, and
  0002-0004 skip a column that already exists. A pre-Alembic file then
  upgrades in place (tested), at the cost of revisions that check
  before they alter.
- `db/schema.sql` is kept as a mirror of head for the fast test
  fixtures. A test builds one file from migrations and one from
  schema.sql, and compares tables, columns, indexes, foreign keys,
  CHECK counts and the FTS table.
- The search box quotes each word as an FTS phrase. FTS operators typed
  by the user (`OR`, `NEAR(`, `*`, `-`) are searched as words and
  cannot change the query.

### Known limits

- No triggers until B5, as decided in B1. A new incident is indexed
  only by the next `'rebuild'`: after a seed or reseed, after a
  migrate, and on every `ensure_fleet_db` start. Until then the search
  does not find it (tested).
- Cleaning collapses runs of up to 8 spaces (three REPLACE passes), and
  TRIM strips spaces only, not tabs.
- SQLite here runs DDL outside a transaction ("non-transactional DDL"),
  so a revision that fails halfway can leave a partial change.
- Versions are read as text: "1.10" is not compared as greater than
  "1.4".
- synthetic notes repeat 7 strings, so bm25 ranking can't be judged on this data.

## v2 B4 — PostgreSQL and speed

My run of `scripts/measure_b4.py` on `sentinel_large` (100,682 tasks),
PostgreSQL 17.11, 28 Dec 2026.

| Measurement | Before | After |
|---|---|---|
| Agent 67 average (float vs exact half up) | 228.4 (SQLite) | 228.5 (PostgreSQL) |
| Leaderboard SQL after the exact rounding (B2 vs now) | 242.14 ms | 243.09 ms |
| GIN, 100,000 rows, `@> '["triage"]'` | 15.39 ms Seq Scan | 3.31 ms Bitmap Index Scan |
| GIN, 206 agents | - | 0.041 ms Seq Scan (rightly) |
| Composite (agent_id, created_at): agent_id = 5 | - | 0.10 ms Bitmap Index Scan |
| Composite: created_at alone, one day | - | 9.13 ms Seq Scan |
| 10,000 inserts: 3 indexes vs 7 | 39.16 ms | 80.39 ms |
| VACUUM ANALYZE (TEMP copy), agent 5 | 0.15 ms Bitmap Heap Scan | 0.09 ms Index Only Scan |
| Pool off vs on, per query (50 queries) | 54.33 ms | 26.46 ms |
| Two writers x 1,000: SQLite vs PostgreSQL | 24950.9 ms, 1 failed | 440.8 ms, 0 failed |
| degrading_agents with (agent_id, finished_at, id) | 190.71 ms | 168.35 ms |

- Index verdict: no candidate won (rule: 20% faster on a query that
  uses it, none 25% slower), so Claude Code added no index. Revision 0003 is my own (below).
- Noise: slowest_10_named showed x0.61 with an index it did not use.
- My own index (revision 0003, tasks_done_agent) for
  agents_with_min_runs: I predicted a sequential scan because the
  index includes almost every row.
  Before: 23.459 ms, Seq Scan. After (3 runs): ___ ms, Index Only Scan,
  Heap Fetches 0. I was wrong because the index covered the
  query's required columns, avoiding heap access.

## v2 B5 — Safe assignment and honest reports

PostgreSQL only. Assignment: `src/assignment.py`. Revisions: 0004
(unassigned tasks, `agents.open_task_count`) and 0005 (triggers), SQL in
`db/queries/pg/migrations_b5.sql`. Reports: `src/reports_data.py`, page
`views/reports.py`. Demo: `python scripts/lost_update.py`. Numbers:
`python scripts/measure_b5.py`.

### What belongs in a trigger

A rule belongs in a trigger when it must hold whoever writes: a page, a
script or someone typing SQL.

| Rule | Where | Why |
|---|---|---|
| queued -> running -> done or failed | trigger | A CHECK sees only the new row; this rule compares old and new |
| `open_task_count` matches the tasks | trigger | A stored copy goes wrong the first time one writer forgets it |
| Only a queued task may lack an agent | CHECK | One row is enough to decide, so no trigger is needed |
| The agent must exist | foreign key | Built in |

### What does not

| Work | Where | Why |
|---|---|---|
| Choosing the agent | Python | It is policy: it changes often and needs tests |
| Writing the `task_assigned` event | `assign_task` | Only the caller knows why and when; a bulk copy must not invent events |
| Refusing a second assigner | `assign_task`, with a row lock | The caller must be told, and choose what to do next |
| Calls to other systems, slow work | Python, after the commit | A trigger holds its locks until the transaction ends |

A trigger is hidden from anyone reading the Python, so there are only
these two rules, and `src/assignment.py` says who changes the load.

### Decisions

- The trigger alone changes the load. If `assign_task` changed it too,
  each task would count twice. Both are in one transaction, so a
  rollback undoes both.
- An open task has an agent and is queued or running. Assigning a task
  does not start it.
- The status trigger checks updates, not inserts: the SQLite copy
  inserts tasks that are already finished.
- `SELECT ... FOR UPDATE` makes the second assigner wait, then see the
  task is taken. Without it both read "no agent", both write, and the
  first assignment is lost with no error.
- The Reports page never falls back to the primary. If the replica is
  unset, down or really a primary, the page says so.
- The Reports page opens a new replica connection on every load and
  caches nothing. A pooled connection can outlive a replica that is
  shutting down, and would keep showing its data.
- In the funnel, finished includes failed, so it agrees with the Fleet
  page's SLA cards. Within SLA is a lead time under 300 s.

### Known limits

- `task_logs` is built from `tasks` when the fleet is copied. A live
  status change does not add a row.
- `scripts/migrate_to_pg.py` empties PostgreSQL and refills it from
  SQLite, so running it again erases live assignments.
- The app role can still write `open_task_count` directly.
- Assignments to the same agent wait for each other, because each one
  updates that agent's row.
- A replica on the same computer shares its CPU and disk, so it shows
  less gain than a separate server would.

## Target look

![Target look](design/target_look.png)

AI-generated mockup of the target look. Not the current app. Its numbers,
alerts, logins and compliance lines are not real.

## Later

- Wire Dijkstra into the app with measured latencies, then write
  ADR 002 (v2 brings the NumPy routing brain).
- Check whether anything still uses seaborn, plotly or matplotlib;
  if not, remove them from requirements.txt.
- Ranking speed on SQLite: try a covering index or a stored
  run_time_s column. (B4 tried the covering index on PostgreSQL:
  the planner never chose it, and forcing it made the leaderboard
  about 2x slower.)
- Black (88) re-joins lines wrapped at 76; decide with appa: set Black to 76
  for the whole repo in its own commit, or relax the 76 rule.  
- Cycle detection: stop recursion when an agent already appears in the visited path, preventing infinite loops.  
- A separate owner role for migrations; the app role keeps only
  SELECT, INSERT, UPDATE and DELETE.
- If the ORM is ever used on PostgreSQL, the Agent model needs JSONB
  and BOOLEAN types.
- events.payload is still TEXT; JSONB on PostgreSQL.

### Measured (my run, 30 Dec 2026, sentinel_large)

| Measurement | Median | p95 |
|---|---:|---:|
| Replica lag, 100 commits | 0.40 ms | __ ms (worst __ ms) |
| 100 assignments, no report | 1.05 ms | 1.40 ms |
| 100 assignments, report on the primary | 1.05 ms | 1.76 ms |
| 100 assignments, report on the replica | 1.05 ms | 1.45 ms |

- lost_update.py: without the lock, agent 5's assignment was lost with
  no error; with FOR UPDATE, B waited 34 ms, then got TaskTaken.
- Fail halfway: task agent, open_task_count and events were the same
  before and after.
- Readers do not block writers, and this laptop has 12 CPUs, so the
  median did not move; the report on the primary showed in the p95.
| Replica lag, 100 commits | 0.40 ms | 0.45 ms (worst 1.15 ms) |  

## v2 B6 — The fleet as numbers

My runs of scripts/measure_b6.py, 31 Dec 2026, standard fleet.
Training 8,885 tasks, held out 1,207 (the last 7 days before FLEET_NOW).

| Measurement | Result |
|---|---|
| Nested loop vs A @ T.T | 316.69 ms vs 0.651 ms (487x); second run 317.68 ms vs 0.631 ms (503x); one run at 6.81 ms (47x) while the laptop was busy |
| Cosine and Euclidean differ | 11 of 75 task types |
| Cosine and v1.1 latency differ | 65 of 75 task types |
| avg_ms share of the unscaled distance | 99.9990% |
| Variance kept in 2D | 51.4% (the map loses 48.6%) |
| Most distant agent | agent 49 (144 tasks), 9.77 std |
| Capacity, 10% more tasks | rank A 3, rank [A\|b] 4: no answer |
| Solve vs inverse, nearly singular | miss 4.2e-15 vs 5.4e-04; error in x 2.0e-03 vs 2.2e-03 |
| SVD, agents x hour | k = 9 of 24 keeps 90.2%; rebuild error 31.3% |

- Cosine and Euclidean disagree when an agent points the right way but
  overshoots: agent 83 for retry delivery (load -2.9 where -1 is ideal).
- "Differs" is not "better": the task weights are set by hand.
- Agent 49 is slow and busy, not loaded, and 144 tasks make it a
  well-supported outlier.

## Later

- Agents with few training tasks win by luck (agent 141: 138 wins on
  5 tasks). B9-B10 intervals and B11's "few data" label handle it.
- src/routing_data.py reads SQLite; B11 must point it at the live
  PostgreSQL fleet.

## v2 B7 — Slopes you can trust

My run of scripts/measure_b7.py, 2 Jan 2027, standard fleet, seed 2026.
Training 8,885 tasks (97.11% met SLA), held out 1,207 (96.35%).
The scaler is fitted on the training rows only.

| Check | Largest analytic-numeric difference |
|---|---|
| Product rule, load * (1 - load) | 4.1e-12 |
| Quotient rule | 2.9e-10 |
| Routing gradient, 8,885 tasks | 7.9e-11: agree |
| Routing gradient, the 2 left out | 1.9: caught |
| Softmax chain, 15 tasks, 40 candidates each | 1.4e-10: agree |
| Chain, loss slope left out | 3.6e-01 to 3.8: caught on every task |
| Chain, softmax slope left out | 6.0 to 3.2e+04: caught on every task |

- Always answering 0.9711 already costs 0.0281. S21 must beat that.
- A gradient check can fail on the numeric side: at p = 0.0012, -log(p)
  bends so sharply that the numeric slope is off by h²/p³ = 0.0587,
  exactly the gap the test saw. The test moved to ordinary
  probabilities; the formula did not change.
- The chain proves slopes. It is not a trained router.  

## Later

- y counts fast failures as met SLA (time only, as in sla.sql);
  routing may want "done and on time" as a second target.