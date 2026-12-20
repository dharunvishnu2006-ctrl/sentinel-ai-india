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
 - 20 Dec 2026, v2 B1: restart - nothing is lost; and an agent's status
  two hours ago, straight from history. 

