"""Measure B3: names, LIKE vs FTS5, and N+1 (median of many)."""

import sqlite3
import statistics
import sys
import time
from contextlib import closing
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.bootstrap import ensure_fleet_db, rebuild_fts  # noqa: E402
from src.db import (  # noqa: E402
    agents_with_tasks,
    connect,
    count_statements,
    execute,
    fleet_db_path,
    session_scope,
)
from src.queries import run  # noqa: E402

LARGE_DB = ROOT / "data" / "sentinel_large.db"
REPEATS = 20
N_AGENTS = 100
WORDS = (("timeout", "timeout"), ("failing", "failed"))
PAGE_LIMIT = 20


def median_ms(job: Callable[[], Any], repeats: int = REPEATS) -> tuple:
    # Time many runs, keep the median.
    timings = []
    result = None
    for _ in range(repeats):
        started = time.perf_counter()
        result = job()
        timings.append((time.perf_counter() - started) * 1000)
    return statistics.median(timings), result


def build(path: Path, size: str) -> None:
    # Migrate and seed, then report.
    started = time.perf_counter()
    counts = ensure_fleet_db(path, size=size)
    seconds = time.perf_counter() - started
    name = path.relative_to(ROOT)
    print(f"{name}: {counts['incidents']:,} incidents, ready in")
    print(f"  {seconds:.2f} s, file {path.stat().st_size:,} bytes")


def names(conn: sqlite3.Connection) -> None:
    # Report clashes and versions found.
    rows = execute(conn, "duplicate_clean_names")
    groups = {r["name_clean"] for r in rows}
    print(f"Duplicates after cleaning: {len(groups)} groups")
    for r in rows:
        print(f"  id {r['id']:>3}  {r['name']!r:<18} -> {r['name_clean']}")
    found = [r for r in execute(conn, "agent_versions") if r["version"]]
    print(f"Versions read from names: {len(found)}")
    for r in found:
        print(f"  id {r['id']}  {r['product']:<20} v{r['version']}")


def plan(conn: sqlite3.Connection, name: str, *params: Any) -> None:
    for r in execute(conn, name, *params):
        print(f"    plan: {r['detail']}")


def search(conn: sqlite3.Connection) -> None:
    # Compare LIKE scan with FTS5.
    indexed = run(conn, "count_notes_fts")[0]["n"]
    total = run(conn, "count_incidents")[0]["n"]
    print(f"FTS rows {indexed:,} = incidents {total:,}: {indexed == total}")
    if indexed != total:
        raise SystemExit("FTS index is out of date")
    rebuild_ms, _ = median_ms(lambda: rebuild_fts(conn), repeats=5)
    print(f"  rebuild of the index: {rebuild_ms:.1f} ms (median of 5)")
    print(f"Search {total:,} notes, median of {REPEATS} runs")
    for word, like_word in WORDS:

        def like() -> list[int]:
            return [r["id"] for r in execute(conn, "notes_like", like_word)]

        def fts() -> list[int]:
            rows = execute(conn, "notes_fts", word, -1)
            return [r["id"] for r in rows]

        def bare() -> list[int]:
            rows = execute(conn, "notes_fts_ids", word)
            return [r["id"] for r in rows]

        def page() -> int:
            return len(execute(conn, "notes_fts", word, PAGE_LIMIT))

        like_ms, like_ids = median_ms(like)
        fts_ms, fts_ids = median_ms(fts)
        bare_ms, bare_ids = median_ms(bare)
        page_ms, page_n = median_ms(page)
        same = sorted(fts_ids) == like_ids
        n_like = len(like_ids)
        print(f"  LIKE '%{like_word}%': {like_ms:8.2f} ms, {n_like:,}")
        plan(conn, "explain_notes_like", like_word)
        print(f"  FTS '{word}':{'':<6}{fts_ms:8.2f} ms, {len(fts_ids):,}")
        plan(conn, "explain_notes_fts", word, -1)
        print(f"  FTS ids only:{'':<5}{bare_ms:8.2f} ms, {len(bare_ids):,}")
        print(f"  FTS top {PAGE_LIMIT} (page): {page_ms:8.2f} ms, {page_n}")
        print(f"  same incidents: {same and bare_ids == like_ids}")
        print(
            f"  LIKE / FTS ratio: ranked {like_ms / fts_ms:.1f}x,"
            f" ids {like_ms / bare_ms:.1f}x, top {like_ms / page_ms:.1f}x"
        )
        if not same or bare_ids != like_ids:
            raise SystemExit(f"LIKE and FTS disagree on {word}")
    miss = len(execute(conn, "notes_like", "failing"))
    print(f"  LIKE '%failing%' finds {miss}: no stemming")


def n_plus_one(path: Path) -> None:
    # Count statements per loading style.
    print(f"Touch agent.tasks for {N_AGENTS} agents")
    for eager in ("lazy", "joined", "selectin"):
        with session_scope(path) as session:
            engine = session.get_bind()
            with count_statements(engine) as seen:
                started = time.perf_counter()
                loaded = agents_with_tasks(session, N_AGENTS, eager)
                ms = (time.perf_counter() - started) * 1000
        tasks = sum(loaded.values())
        print(f"  {eager:<9}{len(seen):>4} statements  {ms:8.2f} ms")
        print(f"  {'':<9}{len(loaded)} agents, {tasks:,} tasks")


def main() -> int:
    standard = fleet_db_path()
    build(standard, "standard")
    build(LARGE_DB, "large")
    print()
    with closing(connect(standard)) as conn:
        names(conn)
    print()
    with closing(connect(LARGE_DB)) as conn:
        search(conn)
    print()
    n_plus_one(standard)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
