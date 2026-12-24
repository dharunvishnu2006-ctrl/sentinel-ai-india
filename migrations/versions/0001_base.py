"""B1 + B2 base schema (frozen).

Revision ID: 0001
Revises:
IF NOT EXISTS lets a pre-Alembic file upgrade in place.
"""

from alembic import op

from src.queries import load

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

TABLES = (
    "agents",
    "tasks",
    "events",
    "incidents",
    "routing_log",
    "agent_status_history",
    "heartbeats",
    "fleet_meta",
)
INDEXES = (
    "one_current_status",
    "tasks_agent",
    "tasks_created",
    "tasks_status",
    "events_agent",
    "incidents_agent",
    "routing_agent",
    "agents_supervisor",
    "heartbeats_agent_at",
)
# Drop children before their parents.
DROPS = (
    "routing_log",
    "agent_status_history",
    "heartbeats",
    "fleet_meta",
    "incidents",
    "events",
    "tasks",
    "agents",
)


def upgrade() -> None:
    bind = op.get_bind()
    for table in TABLES:
        bind.exec_driver_sql(load(f"m0001_table_{table}"))
    for index in INDEXES:
        bind.exec_driver_sql(load(f"m0001_index_{index}"))


def downgrade() -> None:
    bind = op.get_bind()
    for table in DROPS:
        bind.exec_driver_sql(load(f"m0001_drop_{table}"))
