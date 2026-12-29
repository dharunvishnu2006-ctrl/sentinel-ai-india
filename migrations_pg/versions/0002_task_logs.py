"""task_logs: one row per task status change (v2 B4).

Revision ID: 0002
Revises: 0001
Built from tasks: queued at created_at, running at started_at,
done|failed at finished_at. PARTITION BY RANGE (at), one
partition per month of the fleet plus a DEFAULT partition.
Static statements only: no DO block, no PL/pgSQL.
"""

from alembic import op

from src.queries import POSTGRESQL, load

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

# Parent first, then each partition.
STEPS = (
    "table_task_logs",
    "part_2026_10",
    "part_2026_11",
    "part_2026_12",
    "part_default",
    "fill_task_logs",
)


def upgrade() -> None:
    bind = op.get_bind()
    for step in STEPS:
        bind.exec_driver_sql(load(f"pg_m0002_{step}", POSTGRESQL))


def downgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql(load("pg_m0002_drop_task_logs", POSTGRESQL))
