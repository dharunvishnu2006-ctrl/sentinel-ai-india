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
- 193 of 200 agents are active at the anchor time 2026-12-14 00:00 UTC.
  6 tasks are still open, and all 6 have been queued over 5 minutes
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
- Queries keep to one table plus subqueries (`IN`, derived tables).
  Agent names are joined in Python, because JOINs arrive in B2.

### Known limits

- `agents.capabilities` and `incidents.signals` are lists stored as
  text, not child tables.
- Messy agent names (spaces, capitals) are stored raw and shown raw.
- Black (88) re-joins lines wrapped at 76. B1 code avoids this with
  magic trailing commas and shorter expressions; the repo-wide setting
  is still open (see Later).

## Target look

![Target look](design/target_look.png)

AI-generated mockup of the target look. Not the current app. Its numbers,
alerts, logins and compliance lines are not real.

## Later

- Wire Dijkstra into the app with measured latencies, then write
  ADR 002 (v2 brings the NumPy routing brain).
- Check whether anything still uses seaborn, plotly or matplotlib;
  if not, remove them from requirements.txt.
- Black (88) re-joins lines wrapped at 76; decide with appa: set Black to 76
  for the whole repo in its own commit, or relax the 76 rule.  