-- B3: read a schema back, to compare builds.
-- Positional ? parameters; run with src.db.execute.

-- name: schema_objects
SELECT type, name, tbl_name, sql
FROM sqlite_master
WHERE name NOT LIKE 'sqlite~_%' ESCAPE '~'
  AND name != 'alembic_version'
ORDER BY type, name;

-- name: table_columns
SELECT cid, name, type, "notnull", dflt_value, pk
FROM pragma_table_info(?)
ORDER BY cid;

-- name: table_indexes
SELECT name, "unique", origin, partial
FROM pragma_index_list(?)
ORDER BY name;

-- name: index_columns
SELECT seqno, name
FROM pragma_index_info(?)
ORDER BY seqno;

-- name: table_foreign_keys
SELECT "table", "from", "to"
FROM pragma_foreign_key_list(?)
ORDER BY "from";

-- name: alembic_head
SELECT version_num FROM alembic_version;
