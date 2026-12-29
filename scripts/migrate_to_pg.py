"""Copy the SQLite fleet into PostgreSQL (v2 B4).

Upgrades the source to the SQLite head (as the app does at
start-up) and the target to the migrations_pg head, then copies every
table in one transaction and prints the row count on both sides.
The target URL comes from an environment variable (.env); only
the database name is printed.
"""

import argparse
import sys
import time
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

from src.db import connect, fleet_db_path, migrate  # noqa: E402
from src.pg import (  # noqa: E402
    APP_ENV,
    db_name,
    make_pg_engine,
    migrate_pg,
    require_url,
)
from src.pg_copy import COPY_ORDER, copy_fleet  # noqa: E402
from src.queries import run  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        type=Path,
        default=fleet_db_path(),
        help="SQLite fleet file (default: data/fleet.db)",
    )
    parser.add_argument(
        "--target-env",
        default=APP_ENV,
        help="variable holding the target URL (default: DATABASE_URL)",
    )
    args = parser.parse_args(argv)
    if not args.source.exists():
        print(f"No SQLite file at {args.source}")
        return 1
    load_dotenv()
    url = require_url(args.target_env)
    # Bring both sides to their heads.
    migrate(args.source)
    migrate_pg(url)
    engine = make_pg_engine(url, pool=False)
    started = time.perf_counter()
    try:
        with closing(connect(args.source)) as source:
            report = copy_fleet(source, engine)
        with engine.connect() as pg:
            role = run(pg, "pg_current_role")[0]
    finally:
        engine.dispose()
    seconds = time.perf_counter() - started
    print(f"Source (SQLite): {args.source.name}")
    print(f"Target (PostgreSQL): {db_name(url)} via {args.target_env}")
    print(f"Role: {role['role_name']}, superuser {role['is_superuser']}")
    print(f"  {'table':<22}{'SQLite':>9}{'PostgreSQL':>12}")
    for table in COPY_ORDER:
        lite = report.sqlite_counts[table]
        pg_n = report.pg_counts[table]
        print(f"  {table:<22}{lite:>9,}{pg_n:>12,}")
    print("Built in PostgreSQL from the copied rows:")
    for table, n in report.derived.items():
        print(f"  {table:<22}{'-':>9}{n:>12,}")
    print("Next generated id after the sequence reset:")
    for table, next_id in report.next_ids.items():
        print(f"  {table:<22}{next_id:>9,}")
    print(f"One transaction, took {seconds:.2f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
