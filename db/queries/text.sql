-- B3: text cleaning, versions and search.
-- Positional ? parameters; run with src.db.execute.

-- name: clean_name
SELECT LOWER(TRIM(REPLACE(REPLACE(REPLACE(
           ?, '  ', ' '), '  ', ' '), '  ', ' '))) AS name_clean;

-- Same rule, named :name for SQLAlchemy text().
-- name: clean_name_named
SELECT LOWER(TRIM(REPLACE(REPLACE(REPLACE(
           :name, '  ', ' '), '  ', ' '), '  ', ' '))) AS name_clean;

-- Agents whose cleaned name is shared.
-- name: duplicate_clean_names
SELECT a.id, a.name, a.name_clean, d.n
FROM agents AS a
INNER JOIN (
    SELECT name_clean, COUNT(*) AS n
    FROM agents
    GROUP BY name_clean
    HAVING COUNT(*) > 1
) AS d ON d.name_clean = a.name_clean
ORDER BY a.name_clean, a.id;

-- "cloudshield-agent v2.3" -> product + "2.3".
-- A digit must follow " v"; else NULL.
-- name: agent_versions
SELECT id,
       name_clean,
       CASE WHEN INSTR(name_clean, ' v') > 0
             AND SUBSTR(name_clean, INSTR(name_clean, ' v') + 2, 1)
                 BETWEEN '0' AND '9'
            THEN SUBSTR(name_clean, INSTR(name_clean, ' v') + 2)
       END AS version,
       CASE WHEN INSTR(name_clean, ' v') > 0
             AND SUBSTR(name_clean, INSTR(name_clean, ' v') + 2, 1)
                 BETWEEN '0' AND '9'
            THEN REPLACE(
                name_clean,
                SUBSTR(name_clean, INSTR(name_clean, ' v')),
                '')
       END AS product
FROM agents
ORDER BY id;

-- LIKE with a leading % cannot use an index.
-- name: notes_like
SELECT id, agent_id, opened_at, severity, notes
FROM incidents
WHERE notes LIKE '%' || ? || '%'
ORDER BY id;

-- name: explain_notes_like
EXPLAIN QUERY PLAN
SELECT id, agent_id, opened_at, severity, notes
FROM incidents
WHERE notes LIKE '%' || ? || '%'
ORDER BY id;

-- The hand-tuned query: FTS5 MATCH, bm25 rank.
-- bm25 is lower for a better match. LIMIT -1 = all.
-- name: notes_fts
SELECT i.id,
       i.agent_id,
       a.name_clean AS agent,
       i.opened_at,
       i.severity,
       i.notes,
       bm25(incident_notes_fts) AS score
FROM incident_notes_fts
INNER JOIN incidents AS i ON i.id = incident_notes_fts.rowid
INNER JOIN agents AS a ON a.id = i.agent_id
WHERE incident_notes_fts MATCH ?
ORDER BY score, i.id
LIMIT ?;

-- Bare index lookup: no join, no rank.
-- name: notes_fts_ids
SELECT rowid AS id
FROM incident_notes_fts
WHERE incident_notes_fts MATCH ?
ORDER BY rowid;

-- name: explain_notes_fts
EXPLAIN QUERY PLAN
SELECT i.id,
       i.agent_id,
       a.name_clean AS agent,
       i.opened_at,
       i.severity,
       i.notes,
       bm25(incident_notes_fts) AS score
FROM incident_notes_fts
INNER JOIN incidents AS i ON i.id = incident_notes_fts.rowid
INNER JOIN agents AS a ON a.id = i.agent_id
WHERE incident_notes_fts MATCH ?
ORDER BY score, i.id
LIMIT ?;

-- External content: rows live in incidents.
-- No triggers until B5: fill by 'rebuild'.
-- name: create_notes_fts
CREATE VIRTUAL TABLE IF NOT EXISTS incident_notes_fts USING fts5(
    notes,
    content = 'incidents',
    content_rowid = 'id',
    tokenize = 'porter unicode61'
);

-- name: drop_notes_fts
DROP TABLE IF EXISTS incident_notes_fts;

-- name: rebuild_notes_fts
INSERT INTO incident_notes_fts (incident_notes_fts) VALUES ('rebuild');

-- Raises if index and incidents disagree.
-- name: check_notes_fts
INSERT INTO incident_notes_fts (incident_notes_fts, rank)
VALUES ('integrity-check', 1);

-- Rows actually indexed (shadow table).
-- name: count_notes_fts
SELECT COUNT(*) AS n FROM incident_notes_fts_docsize;
