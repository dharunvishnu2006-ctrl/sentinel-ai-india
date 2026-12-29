-- B4 Part B: two writers, 1,000 inserts each.
-- Portable: the same text runs on SQLite and PostgreSQL.
-- A scratch table, dropped before and after each run.

-- name: writers_drop
DROP TABLE IF EXISTS b4_writers;

-- name: writers_create
CREATE TABLE IF NOT EXISTS b4_writers (
    writer INTEGER NOT NULL,
    n      INTEGER NOT NULL,
    PRIMARY KEY (writer, n)
);

-- name: writers_insert
INSERT INTO b4_writers (writer, n) VALUES (:writer, :n);

-- name: writers_count
SELECT writer, COUNT(*) AS n
FROM b4_writers
GROUP BY writer
ORDER BY writer;
