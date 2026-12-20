import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from src.queries import load

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "db" / "schema.sql"
V1_DB = "data/sentinel.db"
FLEET_DB_ENV = "SENTINEL_FLEET_DB"
DB_TIME = "%Y-%m-%d %H:%M:%S"


def fleet_db_path() -> Path:
    # Prefer the environment override path.
    override = os.environ.get(FLEET_DB_ENV)
    return Path(override) if override else ROOT / "data" / "fleet.db"


def connect(path: str | Path) -> sqlite3.Connection:
    # Enforce foreign keys every time.
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute(load("foreign_keys_on"))
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_PATH.read_text("utf-8"))


def to_db_time(value: datetime | str) -> str:
    # Store UTC to whole seconds.
    if isinstance(value, str):
        return value
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value.strftime(DB_TIME)
