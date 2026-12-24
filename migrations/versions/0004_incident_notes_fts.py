"""Add the FTS5 index over incident notes.

Revision ID: 0004
Revises: 0003
No triggers until B5: 'rebuild' fills it.
"""

from alembic import op

from src.queries import load

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql(load("create_notes_fts"))
    bind.exec_driver_sql(load("rebuild_notes_fts"))


def downgrade() -> None:
    op.get_bind().exec_driver_sql(load("drop_notes_fts"))
