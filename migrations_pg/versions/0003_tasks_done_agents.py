"""Index to optimize agents_with_min_runs.

Revision ID: 0003
Revises: 0002
"""

from alembic import op

from src.queries import POSTGRESQL, load

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql(load("pg_m0003_index_tasks_done_agent", POSTGRESQL))


def downgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql(load("pg_m0003_drop_tasks_done_agent", POSTGRESQL))
