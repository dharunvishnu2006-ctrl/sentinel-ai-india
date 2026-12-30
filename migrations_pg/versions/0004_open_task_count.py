"""Unassigned tasks and agents.open_task_count (v2 B5).

Revision ID: 0004
Revises: 0003
tasks.agent_id may be empty while a task is queued. The load
is filled from the data here; 0005 keeps it correct.
Going back is refused while unassigned tasks exist.
"""

from alembic import op

from src.queries import POSTGRESQL, load

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

UP = (
    "pg_m0004_agent_nullable",
    "pg_m0004_check_agent",
    "pg_m0004_add_count",
    "pg_fill_open_task_count",
)
DOWN = (
    "pg_m0004_agent_not_null",
    "pg_m0004_drop_check",
    "pg_m0004_drop_count",
)


def upgrade() -> None:
    bind = op.get_bind()
    for step in UP:
        bind.exec_driver_sql(load(step, POSTGRESQL))


def downgrade() -> None:
    bind = op.get_bind()
    for step in DOWN:
        bind.exec_driver_sql(load(step, POSTGRESQL))
