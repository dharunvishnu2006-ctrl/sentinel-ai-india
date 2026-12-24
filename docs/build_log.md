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