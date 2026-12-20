"""Time a Python filter against a SQL WHERE on 10,000 rows."""

import statistics
import sys
import time
from contextlib import closing
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.bootstrap import ensure_fleet_db  # noqa: E402
from src.db import connect, fleet_db_path  # noqa: E402
from src.queries import run  # noqa: E402

N_ROWS = 10_000
REPEATS = 50
STATUS = "failed"


def median_ms(job: Callable[[], list]) -> tuple[float, int]:
    # Time many runs, keep the median.
    timings = []
    found = 0
    for _ in range(REPEATS):
        started = time.perf_counter()
        found = len(job())
        timings.append((time.perf_counter() - started) * 1000)
    return statistics.median(timings), found


def main() -> int:
    target = fleet_db_path()
    ensure_fleet_db(target)
    with closing(connect(target)) as conn:

        def python_filter() -> list:
            rows = run(conn, "first_n_tasks", n=N_ROWS)
            return [r for r in rows if r["status"] == STATUS]

        def sql_where() -> list:
            query = "first_n_tasks_where_status"
            return run(conn, query, n=N_ROWS, status=STATUS)

        python_ms, python_n = median_ms(python_filter)
        where_ms, where_n = median_ms(sql_where)
    if python_n != where_n:
        raise SystemExit(f"filters disagree: {python_n} vs {where_n}")
    print(f"Rows scanned: {N_ROWS:,}, filter: status = '{STATUS}'")
    print(f"Median of {REPEATS} runs each")
    print(f"  Python filter : {python_ms:7.2f} ms ({python_n} rows kept)")
    print(f"  SQL WHERE     : {where_ms:7.2f} ms ({where_n} rows kept)")
    print(f"  Ratio         : {python_ms / where_ms:7.1f}x")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
