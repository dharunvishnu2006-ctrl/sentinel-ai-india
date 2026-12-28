"""B1-B3 schema on PostgreSQL, real types.

Revision ID: 0001
Revises:
TIMESTAMPTZ times, BOOLEAN flags, UUID event ids,
JSONB capabilities and a generated tsvector for search.
"""

from alembic import op

from src.queries import POSTGRESQL, load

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
    "agents_name_clean",
    "incidents_notes_tsv",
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
        bind.exec_driver_sql(load(f"pg_m0001_table_{table}", POSTGRESQL))
    for index in INDEXES:
        bind.exec_driver_sql(load(f"pg_m0001_index_{index}", POSTGRESQL))


def downgrade() -> None:
    bind = op.get_bind()
    for table in DROPS:
        bind.exec_driver_sql(load(f"pg_m0001_drop_{table}", POSTGRESQL))
