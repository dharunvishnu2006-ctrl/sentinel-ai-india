"""${message}

Revision ID: ${up_revision}
Revises: ${down_revision | comma,n}
"""

from alembic import op

from src.queries import POSTGRESQL, load

revision = ${repr(up_revision)}
down_revision = ${repr(down_revision)}
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Run named SQL from db/queries/pg.
    ${upgrades if upgrades else "pass"}


def downgrade() -> None:
    # Undo upgrade in reverse order.
    ${downgrades if downgrades else "pass"}
