"""Add agents.name_clean, NOT unique.

Revision ID: 0003
Revises: 0002
Clashes are reported for a human, never refused.
"""

from alembic import op

from src.db import has_column
from src.queries import load

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if not has_column(bind, "agents", "name_clean"):
        bind.exec_driver_sql(load("m0003_add_name_clean"))
    bind.exec_driver_sql(load("m0003_fill_name_clean"))
    bind.exec_driver_sql(load("m0003_index_name_clean"))


def downgrade() -> None:
    bind = op.get_bind()
    # Drop the index before its column.
    bind.exec_driver_sql(load("m0003_drop_index_name_clean"))
    if has_column(bind, "agents", "name_clean"):
        bind.exec_driver_sql(load("m0003_drop_name_clean"))
