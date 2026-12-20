"""Build the synthetic fleet database (fixed seed)."""

import argparse
import sys
import time
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.bootstrap import ensure_fleet_db  # noqa: E402
from src.db import connect, fleet_db_path  # noqa: E402
from src.fleet_data import sla_cards  # noqa: E402
from src.fleet_seed import SEED  # noqa: E402

LARGE_DB = ROOT / "data" / "sentinel_large.db"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--large",
        action="store_true",
        help="~100,000 tasks into data/sentinel_large.db",
    )
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="delete the target file and seed again",
    )
    args = parser.parse_args(argv)
    target = LARGE_DB if args.large else fleet_db_path()
    if args.fresh and target.exists():
        target.unlink()
    size = "large" if args.large else "standard"
    started = time.perf_counter()
    counts = ensure_fleet_db(target, size=size)
    seconds = time.perf_counter() - started
    with closing(connect(target)) as conn:
        cards = sla_cards(conn)
    print(f"Fleet database: {target.relative_to(ROOT)}")
    print(f"Size: {size}, seed {SEED}")
    for table, n in counts.items():
        print(f"  {table:<22}{n:>9,}")
    print("SLA on lead_time_s (created_at -> finished_at):")
    for grade in ("SLA_OK", "SLA_WARN", "SLA_BREACH"):
        print(f"  {grade:<22}{cards[grade]:>9,}")
    print(f"  {'breach rate':<22}{cards['breach_rate_pct']:>8}%")
    print(f"  {'active agents now':<22}{cards['active_agents']:>9}")
    print(f"Took {seconds:.2f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
