-- v1/v1.1 queries, moved out of src/api.py and seed_db.py.
-- Text and results are unchanged.

-- name: v1_create_cloudshield_status
CREATE TABLE IF NOT EXISTS cloudshield_status (
    id INTEGER PRIMARY KEY,
    alerts_count INTEGER,
    timestamp TEXT
);

-- name: v1_create_autopilot_status
CREATE TABLE IF NOT EXISTS autopilot_status (
    id INTEGER PRIMARY KEY,
    datasets_profiled INTEGER,
    timestamp TEXT
);

-- name: v1_insert_cloudshield_status
INSERT INTO cloudshield_status (alerts_count, timestamp)
VALUES (12, datetime('now'));

-- name: v1_insert_autopilot_status
INSERT INTO autopilot_status (datasets_profiled, timestamp)
VALUES (5, datetime('now'));

-- name: v1_latest_alerts
SELECT alerts_count FROM cloudshield_status ORDER BY id DESC LIMIT 1;

-- name: v1_latest_datasets
SELECT datasets_profiled FROM autopilot_status ORDER BY id DESC LIMIT 1;
