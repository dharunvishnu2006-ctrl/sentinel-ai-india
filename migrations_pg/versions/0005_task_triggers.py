"""Status rules and open_task_count, kept by triggers (v2 B5).

Revision ID: 0005
Revises: 0004
The recount runs after the triggers exist: creating them locks
tasks, so no write can slip in between.
"""

from alembic import op

from src.queries import POSTGRESQL, load

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

UP = (
    "pg_m0005_fn_status",
    "pg_m0005_trg_status",
    "pg_m0005_fn_count",
    "pg_m0005_trg_insert",
    "pg_m0005_trg_update",
    "pg_m0005_trg_delete",
    "pg_fill_open_task_count",
)
# Drop triggers before their functions.
DOWN = (
    "pg_m0005_drop_trg_status",
    "pg_m0005_drop_trg_insert",
    "pg_m0005_drop_trg_update",
    "pg_m0005_drop_trg_delete",
    "pg_m0005_drop_fn_status",
    "pg_m0005_drop_fn_count",
)


def upgrade() -> None:
    bind = op.get_bind()
    for step in UP:
        bind.exec_driver_sql(load(step, POSTGRESQL))


def downgrade() -> None:
    bind = op.get_bind()
    for step in DOWN:
        bind.exec_driver_sql(load(step, POSTGRESQL))
