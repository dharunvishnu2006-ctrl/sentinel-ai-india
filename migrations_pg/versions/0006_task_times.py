"""Add task timestamp validation.

Revision ID: 0006
Revises: 0005
"""

from alembic import op
from src.queries import POSTGRESQL, load

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql(load("pg_m0006_fn_task_times", POSTGRESQL))
    bind.exec_driver_sql(load("pg_m0006_trg_task_times", POSTGRESQL))


def downgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql(load("pg_m0006_drop_trg_task_times", POSTGRESQL))
    bind.exec_driver_sql(load("pg_m0006_drop_fn_task_times", POSTGRESQL))
