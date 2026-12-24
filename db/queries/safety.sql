-- B3: the throwaway table for the injection test.
-- The unsafe f-string version lives only in that test.

-- name: injection_create
CREATE TEMP TABLE injection_demo (id INTEGER PRIMARY KEY, name TEXT);

-- name: injection_insert
INSERT INTO injection_demo (id, name) VALUES (?, ?);

-- name: injection_bound
SELECT id, name FROM injection_demo WHERE name = ?;
