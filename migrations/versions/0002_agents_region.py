"""Add agents.region (for B5's ROLLUP).

Revision ID: 0002
Revises: 0001
"""

from alembic import op

from src.db import has_column
from src.queries import load

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    # Skip files built from schema.sql.
    if not has_column(bind, "agents", "region"):
        bind.exec_driver_sql(load("m0002_add_region"))
    # Derive region from rack number.
    bind.exec_driver_sql(load("fill_region"))


def downgrade() -> None:
    bind = op.get_bind()
    if has_column(bind, "agents", "region"):
        bind.exec_driver_sql(load("m0002_drop_region"))
