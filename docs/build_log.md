# Build log

One entry per batch: what Claude Code built, what I changed, caught or
rejected, what I learned, and the time it took.

### Home page polish (v1.1) - 20 Oct 2026

- **What Claude Code built:** src/brand.py, src/home_data.py, the
  views/ pages with st.navigation, the sidebar "Coming next", 20 new
  tests; removed the typed/random Command Centre charts and all HTML.
- **What I changed, caught or rejected:** rejected Dijkstra with
  typed-in latencies and a duplicate route finder on Home; caught
  "degraded" shown as a status, the "Security Breach!" history row
  without a label, views/shared.py not in the plan, the inch-based
  size test that let an ~800 px chart through, Black reformatting 4
  untouched files (reverted), stale test count 54 (real: 77), and the
  false Dijkstra and LLM claims in versions.json and About. By hand:
  amber telemetry bars, About text, versions.json.
- **What I learned:** patch the name where it is looked up -
  patching src.retry.time.sleep froze AppTest because it replaced
  time.sleep for the whole process. BFS counts hops; Dijkstra adds
  costs.
- **Time:** about 3.5 hours (12:30-17:25, with a break).

### v2 B1 - The memory (steps 134-139, 150, 152, 165) - 20 Dec 2026

- **What Claude Code built:** db/schema.sql (6 tables, 3NF) and
  docs/er.md; src/db.py (foreign keys on for every connection),
  src/queries.py (bound parameters only), src/status.py (SCD Type 2
  status history); a seeded synthetic fleet (200 agents, 10,092 tasks,
  2,000 incidents, 2.92% breaches); fleet.sql and sla.sql; the Fleet
  page; data/fleet.db built at first start; all v1.1 inline SQL moved
  to status_v1.sql; 30 new tests (81 -> 111).
- **What I changed, caught or rejected:** decided the SLA grade uses
  lead time (created -> finished, queue included) and "slowest 10"
  uses run time; put the fleet in a separate git-ignored fleet.db so
  sentinel.db stays untouched; moved all inline SQL; rejected a status
  trigger (triggers arrive in B5); asked for synthetic captions and a
  fixed 220 px chart. Claude Code caught julianday rounding 60 s to
  59.999 s and a run() parameter clash. I caught a stray file staged
  by "git add .". Known limit: slowest 10 has no minimum run count
  (S28). By hand: SLA_CRITICAL (> 900 s); on screen I saw it split the
  breach count (295 -> 270), so I fixed the breach rate, added a
  CRITICAL card and a test that the chart total equals BREACH +
  CRITICAL.
- **Before B1:** fixed main.py (Agent -> CloudShieldAgent) and
  seed_db.py lint by hand; requirements.txt UTF-16 -> UTF-8.
- **What I learned:** SQLite enforces foreign keys only when each
  connection turns them on; a comparison with NULL is UNKNOWN, so
  WHERE drops it silently; WHERE filters rows, HAVING filters groups;
  status_at uses a half-open interval [from, to); one rule written in
  four places can quietly disagree.
- **Time:** before B1 07:16-07:40; B1 07:44-09:10 (about 1.5 h; guide
  estimate 2 h).

### v2 B2 - Reading across tables (steps 140-149, 163) - 21 Dec 2026

- **What Claude Code built:** joins.sql, chains.sql, ranking.sql and
  trends.sql (INNER vs LEFT, idle agents, FULL OUTER JOIN of agents and
  heartbeats, self join, correlated vs JOIN vs CTE, a recursive
  delegation chain with a depth limit, ROW_NUMBER/RANK/DENSE_RANK,
  PERCENT_RANK and NTILE, LAG, FIRST_VALUE, both LAST_VALUE frames, a
  7-run moving average); the Fleet Insights page; a heartbeats table
  and 6 idle recruits; a seed version so old fleet.db files rebuild
  themselves; 30 new tests (111 -> 141).
- **What I changed, caught or rejected:** decided heartbeats live in
  their own table with no foreign key, so unknown senders are seen, not
  refused; decided recruits are added after all B1 draws so B1 numbers
  stay the same. Caught that the live demo would keep B1's fleet
  (bootstrap only seeded an empty file), so asked for a seed version;
  pinned the "slower than N%" direction; made the recruits' status and
  the 193 -> 199 change explicit. Worked out that the degrading rule
  fires on 1 in 24 agents by chance (about 8 expected, 6 flagged), so
  the page now says "flagged by the rule, not diagnosed". Claude Code
  found that Python's round() rounds half to even while SQLite does
  not (one agent at 32.25 shifted 117 places), and that SQL ranking was
  2x slower than Python because of an index (B4).
- **By hand:** fastest_per_rack with PARTITION BY rack and DENSE_RANK,
  a rack parameter for the test helper, and a test with a tie inside a
  rack (142 tests).
- **What I learned:** INNER JOIN drops rows with no match, silently;
  DENSE_RANK keeps ties without a gap, ROW_NUMBER invents an order; LAG
  needs ORDER BY and PARTITION BY; the default window frame ends at the
  current row, so LAST_VALUE returns the current run; a depth limit
  stops a cycle but does not detect it.
- **Time:** 21 Dec 07:31-10:55 (about 3.5 h; guide estimate 2.5 h);
  one change myself 24 Dec 11:30-12:00.

### v2 B3 - Text, Python and safety (steps 151, 157-161, 167) - 24 Dec 2026

- **What Claude Code built:** name_clean (TRIM/LOWER on insert), a
  duplicate report and version parsing; an FTS5 index over incident
  notes with stemming and bm25; src/db.py with sqlite3 helpers,
  SQLAlchemy Core list_tasks and ORM models; Alembic revisions
  0001-0004 with downgrades; the injection demo test and an AST test
  that fails on SQL in f-strings; a search box on the Fleet page; seed
  version 3 (text only); 30 new tests (142 -> 172).
- **What I changed, caught or rejected:** decided to keep the raw name
  and add name_clean, not unique, so clashes are reported, not refused;
  seed v3 changes text only. Asked for every new dependency to be
  pinned (Mako came with alembic). Rejected the FTS sync triggers
  (triggers arrive in B5): the index is rebuilt after seeding instead.
  Made the Fleet test check all 5 panel titles. Claude Code found that
  downgrade then upgrade left region empty, and that ranked FTS is
  slower than LIKE here: the gain is stemming, not speed. I saw that 7
  repeated note strings make bm25 ranking impossible to judge.
- **By hand:** revision 0005 (agents.notes) with its downgrade; fixed
  HEAD, the downgrade test (0005 -> 0004 -> 0003 -> 0001 and back) and
  schema.sql. Caught myself: a duplicate fill_region block broke every
  test, and an accidental edit to 0002 - a migration that has run must
  never change.
- **What I learned:** bound parameters keep data apart from SQL;
  escaping only tries to clean it; N+1 is 1 + N queries (101), and
  fewer statements is not always faster (selectin 43 ms beat joined
  72 ms); `-1` always undoes the newest revision.
- **Time:** 24 Dec 14:54-16:57 (about 2 h; guide estimate 2 h); one
  change myself 16:57-17:45.  

### v2 B4 · PostgreSQL and speed

What Claude Code built: the PostgreSQL path behind DATABASE_URL (migrations_pg 0001–0002, 10 query overrides, the copy with equal counts on all 8 tables, the type test, JSONB and tsvector search, the parity test); task_logs partitioned by month; measure_b4.py.

What I changed, caught or rejected: rejected an extra owner role and a DO block; caught a float rounding bug (agent 67: 228.4 vs 228.5; "Slower than" 57 vs 58) and chose exact half-up; caught the "SQLite"/"bm25" labels and "+00:00" times on PostgreSQL; caught that no test existed for the PostgreSQL downgrade; rejected lowering the 20% bar after seeing 14%. My own index (0003): predicted Seq Scan, got Index Only Scan, 23.46 → 11.62 ms.

What I learned: least privilege; SQLite accepts 'seven', PostgreSQL refuses it; a composite index helps only from its first column; an index costs writes (39 → 80 ms for 10,000 inserts); an unused index can look faster, which is noise.

Time: about 9.5 hours over three days, mostly due to PostgreSQL bugs and setup hiccups.

### v2 B5 – Safe assignment and honest reports

* What Claude Code built: revisions 0004–0005 (nullable `agent_id` with a CHECK that only queued tasks may lack an agent, `open_task_count`, status and count triggers); `assign_task` in one transaction with `fail_halfway`; `lost_update.py`; the Reports page on the replica (ROLLUP, funnel, cohorts); `measure_b5.py`.
* What I changed, caught or rejected: accepted the CHECK, because a nullable `agent_id` would otherwise allow a running task with no agent. Claude Code resolved a contradiction in the spec by letting only the trigger write the load. Caught that the Reports page still showed tables after the replica stopped, because it kept an open connection; fixed with a fresh connection per load and a test that failed first. Set up the replica myself. My own revision (0006) added a separate time trigger after I found that an update of `finished_at` alone would bypass the status trigger.
* What I learned: a lost update can happen without an error; `FOR UPDATE` makes the second assigner wait and re-read; triggers enforce rules even through psql, but their logic is less visible; the orchestrator stays on the primary because locks exist there and replicas can lag; reporting on the primary increased p95 from 1.40 to 1.76 ms, while the median stayed at 1.05 ms; replica lag was 0.40 ms median.
* Time: about 7.5 hours over two days (guide estimate: about 3 hours).


### v2 B6 · The fleet as numbers

* What Claude Code built: `routing_data.py` (the one data door, split first, then averaged, scaling fitted on training rows only); `vectors.py` (cosine, Euclidean, rankings, the v1.1 Dijkstra baseline); `matrix.py` (S = A @ T.T, the loop, inverse and det = 0); `pca.py`; `balance.py` (one / no / many answers by rank, solve not inverse, SVD); `measure_b6.py` and three charts.
* What I changed, caught or rejected: asked for plain pytest instead of parallel test groups; rejected a 10-task minimum (not in the spec; noted under Later); checked that `inv` appears only where the spec wants it. Caught a noisy run (47x instead of ~490x) and recorded all three runs. My own change: `top_agents_for`, with the `n <= 0` check before the slice, and a tie test using a twin agent.
* What I learned: cosine sees direction, Euclidean sees the gap, so agent 83 overshoots and still wins on cosine; agents with 5 tasks win by luck; agent 49 is slow, busy and real (144 tasks); the map keeps 51.4% and must say so; skipping the centring makes axis 1 point at the mean; solve satisfies the equations better, but no method rescues a nearly singular system.
* Time: about 2.75 hours (guide estimate: about 3 hours).

### v2 B7 · Slopes you can trust
* What Claude Code built: calculus.py (numeric derivative and gradient, product and quotient examples, routing_cost and routing_gradient); training_rows() and held_out_rows() with the scaler fitted on training only; backprop.py (score, softmax, cross-entropy, one backward function per stage, drop_factor); measure_b7.py.
* What I changed, caught or rejected: chose y = time only and queued-past-300 s = missed; caught that it ran pytest in parallel groups again against my instruction; judged its changed test input a fix, not a fudge (the error h²/p³ was predicted and matched). My own change: a hand-calculated gradient test at w = 0, [−4/3, −10/3, −4/3].
* What I learned: a wrong gradient raises no error, only the numeric check catches it; a check can also fail on the numeric side; X.T @ miss is my Σ in one step; p − y comes from two local slopes multiplied; always guessing 0.9711 costs 0.0281, the number S21 must beat.
* Time: about 2.75 hours (guide estimate: about 2 hours).