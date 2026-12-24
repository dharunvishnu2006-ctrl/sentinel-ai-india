
-- B2 step 3: ranking agents by average run_time_s.
-- Rank on the shown value, ROUND(avg, 1), so shown ties are real
-- ties. Order is ascending: place 1 is the fastest agent.
-- Agents with no finished run are not ranked.

-- name: rank_side_by_side
-- ROW_NUMBER splits a tie; RANK and DENSE_RANK keep it.
WITH agent_avg AS (
    SELECT agent_id,
           ROUND(AVG(unixepoch(finished_at) - unixepoch(started_at)), 1)
               AS avg_run_time_s
    FROM tasks
    WHERE started_at IS NOT NULL AND finished_at IS NOT NULL
    GROUP BY agent_id
)
SELECT g.agent_id,
       a.name,
       g.avg_run_time_s,
       ROW_NUMBER() OVER (ORDER BY g.avg_run_time_s) AS by_row_number,
       RANK() OVER (ORDER BY g.avg_run_time_s) AS by_rank,
       DENSE_RANK() OVER (ORDER BY g.avg_run_time_s) AS by_dense_rank
FROM agent_avg AS g
INNER JOIN agents AS a ON a.id = g.agent_id
ORDER BY g.avg_run_time_s, g.agent_id;

-- name: best_per_kind
-- Fastest per kind; a tie keeps both.
WITH agent_avg AS (
    SELECT agent_id,
           ROUND(AVG(unixepoch(finished_at) - unixepoch(started_at)), 1)
               AS avg_run_time_s
    FROM tasks
    WHERE started_at IS NOT NULL AND finished_at IS NOT NULL
    GROUP BY agent_id
),
ranked AS (
    SELECT a.kind,
           g.agent_id,
           a.name,
           g.avg_run_time_s,
           DENSE_RANK() OVER (
               PARTITION BY a.kind
               ORDER BY g.avg_run_time_s
           ) AS kind_place
    FROM agent_avg AS g
    INNER JOIN agents AS a ON a.id = g.agent_id
)
SELECT kind, agent_id, name, avg_run_time_s, kind_place
FROM ranked
WHERE kind_place = 1
ORDER BY kind, agent_id;

-- name: rank_distribution
-- NTILE needs a tie-break to be repeatable.
WITH agent_avg AS (
    SELECT agent_id,
           ROUND(AVG(unixepoch(finished_at) - unixepoch(started_at)), 1)
               AS avg_run_time_s
    FROM tasks
    WHERE started_at IS NOT NULL AND finished_at IS NOT NULL
    GROUP BY agent_id
)
SELECT agent_id,
       avg_run_time_s,
       PERCENT_RANK() OVER (ORDER BY avg_run_time_s) AS pct_rank,
       CUME_DIST() OVER (ORDER BY avg_run_time_s) AS cume_dist,
       NTILE(4) OVER (ORDER BY avg_run_time_s, agent_id) AS quartile
FROM agent_avg
ORDER BY avg_run_time_s, agent_id;

-- name: leaderboard
-- DENSE_RANK, never ROW_NUMBER: tied agents share a place.
-- slower_than_pct = share of the other ranked agents that are
-- strictly faster: fastest 0, slowest 100.
WITH agent_avg AS (
    SELECT agent_id,
           COUNT(*) AS n_runs,
           ROUND(AVG(unixepoch(finished_at) - unixepoch(started_at)), 1)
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
       CAST(ROUND(
           100 * PERCENT_RANK() OVER (ORDER BY g.avg_run_time_s)
       ) AS INTEGER) AS slower_than_pct
FROM agent_avg AS g
INNER JOIN agents AS a ON a.id = g.agent_id
ORDER BY place, g.agent_id;

-- name: finished_run_times
-- Raw rows for the Python sort comparison.
SELECT agent_id,
       unixepoch(finished_at) - unixepoch(started_at) AS run_time_s
FROM tasks
WHERE started_at IS NOT NULL AND finished_at IS NOT NULL;

-- name: fastest_per_rack
-- Fastest agent per rack; ties keep all agents.
WITH agent_avg AS (
    SELECT agent_id,
           ROUND(AVG(unixepoch(finished_at) - unixepoch(started_at)), 1)
               AS avg_run_time_s
    FROM tasks
    WHERE started_at IS NOT NULL AND finished_at IS NOT NULL
    GROUP BY agent_id
),
ranked AS (
    SELECT a.rack,
           g.agent_id,
           a.name,
           g.avg_run_time_s,
           DENSE_RANK() OVER (
               PARTITION BY a.rack
               ORDER BY g.avg_run_time_s
           ) AS rack_place
    FROM agent_avg AS g
    INNER JOIN agents AS a ON a.id = g.agent_id
)
SELECT rack, agent_id, name, avg_run_time_s, rack_place
FROM ranked
WHERE rack_place = 1
ORDER BY rack, agent_id;
