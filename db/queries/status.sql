-- Status is SCD Type 2: close the old row, insert a new one.
-- The status column is never updated.

-- name: close_current_status
UPDATE agent_status_history
SET valid_to = :at, is_current = 0
WHERE agent_id = :agent_id AND is_current = 1;

-- name: insert_status
INSERT INTO agent_status_history
    (agent_id, status, valid_from, valid_to, is_current)
VALUES (:agent_id, :status, :valid_from, :valid_to, :is_current);

-- name: status_at
SELECT status
FROM agent_status_history
WHERE agent_id = :agent_id
  AND valid_from <= :at
  AND (valid_to IS NULL OR valid_to > :at)
ORDER BY valid_from DESC
LIMIT 1;

-- name: status_history
SELECT agent_id, status, valid_from, valid_to, is_current
FROM agent_status_history
WHERE agent_id = :agent_id
ORDER BY valid_from;
