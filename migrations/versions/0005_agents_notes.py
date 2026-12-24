"""Add notes column to agents.

Revision ID: 0005
Revises: 0004
"""

from alembic import op

from src.db import has_column
from src.queries import load

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()

    if not has_column(bind, "agents", "notes"):
        bind.exec_driver_sql(load("m0005_add_notes"))


def downgrade() -> None:
    bind = op.get_bind()

    if has_column(bind, "agents", "notes"):
        bind.exec_driver_sql(load("m0005_drop_notes"))
