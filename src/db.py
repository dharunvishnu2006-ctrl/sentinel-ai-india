"""One data-access layer for the fleet (v2 B3).

- sqlite3: connect, open_db, execute (? parameters only).
- SQLAlchemy Core: list_tasks, built from optional filters.
- ORM: Agent, Task, Event, Incident, one session per request.
- Alembic: migrate() brings a file to the head revision.
Rule: ORM for create/update, Core for reports, raw SQL for
the one hand-tuned query (notes_fts). See docs/design.md.
"""

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from sqlalchemy import (
    URL,
    Connection,
    Engine,
    ForeignKey,
    Integer,
    Text,
    create_engine,
    event,
    select,
    text,
)
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    joinedload,
    mapped_column,
    relationship,
    selectinload,
)

from src.queries import load

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "db" / "schema.sql"
ALEMBIC_INI = ROOT / "alembic.ini"
V1_DB = "data/sentinel.db"
FLEET_DB_ENV = "SENTINEL_FLEET_DB"
DB_TIME = "%Y-%m-%d %H:%M:%S"
EAGER = ("lazy", "joined", "selectin")


def fleet_db_path() -> Path:
    # Prefer the environment override path.
    override = os.environ.get(FLEET_DB_ENV)
    return Path(override) if override else ROOT / "data" / "fleet.db"


# --- sqlite3 helpers --------------------------------------------------


def connect(path: str | Path) -> sqlite3.Connection:
    # Enforce foreign keys every time.
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute(load("foreign_keys_on"))
    return conn


@contextmanager
def open_db(path: str | Path) -> Iterator[sqlite3.Connection]:
    # Close the connection, even on error.
    conn = connect(path)
    try:
        yield conn
    finally:
        conn.close()


def execute(
    conn: sqlite3.Connection,
    name: str,
    *params: Any,
) -> list[sqlite3.Row]:
    # Bind ? parameters; never format text.
    return conn.execute(load(name), params).fetchall()


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_PATH.read_text("utf-8"))


def to_db_time(value: datetime | str) -> str:
    # Store UTC to whole seconds.
    if isinstance(value, str):
        return value
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value.strftime(DB_TIME)


# --- Alembic ----------------------------------------------------------


def sqlite_url(path: str | Path) -> URL:
    return URL.create("sqlite", database=str(path))


def has_column(bind: Connection, table: str, column: str) -> bool:
    # Read columns through a bound pragma.
    rows = bind.exec_driver_sql(load("table_columns"), (table,))
    return column in {r[1] for r in rows}


def migrate(path: str | Path, revision: str = "head") -> None:
    # Upgrade one file to a revision.
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ALEMBIC_INI))
    cfg.attributes["db_path"] = str(path)
    command.upgrade(cfg, revision)


def downgrade(path: str | Path, revision: str) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ALEMBIC_INI))
    cfg.attributes["db_path"] = str(path)
    command.downgrade(cfg, revision)


# --- SQLAlchemy engine ------------------------------------------------


def _foreign_keys_on(dbapi_conn: Any, _record: Any) -> None:
    dbapi_conn.execute(load("foreign_keys_on"))


def make_engine(path: str | Path) -> Engine:
    # Turn foreign keys on per connection.
    engine = create_engine(sqlite_url(path))
    event.listen(engine, "connect", _foreign_keys_on)
    return engine


@contextmanager
def count_statements(engine: Engine) -> Iterator[list[str]]:
    # Record every statement sent.
    seen: list[str] = []

    def spy(conn, cursor, statement, params, context, many):
        seen.append(statement)

    event.listen(engine, "before_cursor_execute", spy)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", spy)


# --- ORM models -------------------------------------------------------


class Base(DeclarativeBase):
    pass


class Agent(Base):
    __tablename__ = "agents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(Text, unique=True)
    kind: Mapped[str] = mapped_column(Text)
    rack: Mapped[str] = mapped_column(Text)
    supervisor_id: Mapped[int | None] = mapped_column(
        ForeignKey("agents.id"),
    )
    capabilities: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text)
    region: Mapped[str | None] = mapped_column(Text)
    name_clean: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)

    tasks: Mapped[list["Task"]] = relationship(
        back_populates="agent",
        order_by="Task.id",
    )
    events: Mapped[list["Event"]] = relationship(back_populates="agent")
    incidents: Mapped[list["Incident"]] = relationship(
        back_populates="agent",
    )


class Task(Base):
    __tablename__ = "tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    agent_id: Mapped[int] = mapped_column(ForeignKey("agents.id"))
    urgency: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(Text)
    started_at: Mapped[str | None] = mapped_column(Text)
    finished_at: Mapped[str | None] = mapped_column(Text)

    agent: Mapped[Agent] = relationship(back_populates="tasks")


class Event(Base):
    __tablename__ = "events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    agent_id: Mapped[int] = mapped_column(ForeignKey("agents.id"))
    kind: Mapped[str] = mapped_column(Text)
    payload: Mapped[str] = mapped_column(Text)
    at: Mapped[str] = mapped_column(Text)

    agent: Mapped[Agent] = relationship(back_populates="events")


class Incident(Base):
    __tablename__ = "incidents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    agent_id: Mapped[int] = mapped_column(ForeignKey("agents.id"))
    opened_at: Mapped[str] = mapped_column(Text)
    severity: Mapped[int] = mapped_column(Integer)
    signals: Mapped[str] = mapped_column(Text)
    notes: Mapped[str] = mapped_column(Text)

    agent: Mapped[Agent] = relationship(back_populates="incidents")


@contextmanager
def session_scope(path: str | Path) -> Iterator[Session]:
    # Open one session per request.
    engine = make_engine(path)
    session = Session(engine)
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
        engine.dispose()


def clean_name(session: Session, name: str) -> str:
    # Reuse the SQL cleaning rule.
    row = session.execute(text(load("clean_name_named")), {"name": name})
    return str(row.scalar_one())


def add_agent(session: Session, **fields: Any) -> Agent:
    # Create through the ORM, name cleaned.
    agent = Agent(**fields)
    agent.name_clean = clean_name(session, fields["name"])
    session.add(agent)
    return agent


def agents_with_tasks(
    session: Session,
    limit: int,
    eager: str = "lazy",
) -> dict[int, int]:
    # Touch agent.tasks for each agent.
    if eager not in EAGER:
        raise ValueError(f"unknown loading: {eager}")
    query = select(Agent).order_by(Agent.id).limit(limit)
    if eager == "joined":
        query = query.options(joinedload(Agent.tasks))
    elif eager == "selectin":
        query = query.options(selectinload(Agent.tasks))
    agents = session.scalars(query).unique().all()
    return {a.id: len(a.tasks) for a in agents}


# --- SQLAlchemy Core reports ------------------------------------------


def list_tasks(
    conn: Connection,
    agent: int | None = None,
    status: str | None = None,
    since: datetime | str | None = None,
) -> list[dict[str, Any]]:
    # Add one WHERE per given filter.
    tasks = Task.__table__
    query = select(
        tasks.c.id,
        tasks.c.agent_id,
        tasks.c.name,
        tasks.c.status,
        tasks.c.created_at,
    )
    if agent is not None:
        query = query.where(tasks.c.agent_id == agent)
    if status is not None:
        query = query.where(tasks.c.status == status)
    if since is not None:
        query = query.where(tasks.c.created_at >= to_db_time(since))
    query = query.order_by(tasks.c.created_at, tasks.c.id)
    return [dict(r._mapping) for r in conn.execute(query)]
