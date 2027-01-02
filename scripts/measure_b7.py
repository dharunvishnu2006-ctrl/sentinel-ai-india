"""Measure B7: every slope against its numeric estimate."""

import sys
from functools import partial
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.backprop import (  # noqa: E402
    DROPS,
    chain_gradient,
    chain_loss,
)
from src.bootstrap import ensure_fleet_db  # noqa: E402
from src.calculus import (  # noqa: E402
    STEP,
    largest_difference,
    load_score,
    load_score_slope,
    numeric_derivative,
    numeric_gradient,
    routing_cost,
    routing_gradient,
    useful,
    useful_slope,
)
from src.db import fleet_db_path  # noqa: E402
from src.fleet_seed import FLEET_NOW, SEED  # noqa: E402
from src.routing_data import (  # noqa: E402
    ROUTING_FEATURES,
    Fleet,
    RoutingTables,
    Scaler,
    build_fleet,
    candidate_rows,
    example_tasks,
    held_out_start,
    read_rows,
    split_tables,
)

LOADS = (0.1, 0.3, 0.5, 0.9)
TOLERANCE = 1e-6


def verdict(gap: float) -> str:
    return "agree" if gap < TOLERANCE else "DIFFERENT"


def data(tables: RoutingTables) -> None:
    print(f"Held-out week: {held_out_start()} to {FLEET_NOW}")
    pairs = (
        ("training", tables.train_x, tables.train_y),
        ("held out", tables.held_x, tables.held_y),
    )
    for name, x, y in pairs:
        missed = int((y == 0).sum())
        print(f"  {name}: X {x.shape}, y {y.shape}")
        print(f"    met SLA {y.mean():.2%}, missed {missed}")
    print(f"  {'feature':<14}{'mean':>12}{'std':>12}   (training only)")
    fitted = zip(ROUTING_FEATURES, tables.scaler.mean, tables.scaler.std)
    for feature, mean, std in fitted:
        print(f"  {feature:<14}{mean:>12.3f}{std:>12.3f}")


def rules() -> None:
    cases = (
        ("product rule: load * (1 - load)", useful, useful_slope),
        ("quotient rule: that / delay", load_score, load_score_slope),
    )
    print(f"Product and quotient rules, step {STEP:g}")
    for title, f, slope in cases:
        print(f"  {title}")
        for load in LOADS:
            exact, numeric = slope(load), numeric_derivative(f, load)
            gap = abs(exact - numeric)
            print(
                f"    load {load}: slope {exact:+.6f}, "
                f"numeric {numeric:+.6f}, gap {gap:.1e}"
            )


def routing(tables: RoutingTables) -> bool:
    x, y = tables.train_x, tables.train_y
    w = np.random.default_rng(SEED).normal(size=x.shape[1])
    numeric = numeric_gradient(lambda v: routing_cost(v, x, y), w)
    right = largest_difference(routing_gradient(w, x, y), numeric)
    dropped = routing_gradient(w, x, y, drop_factor=True)
    wrong = largest_difference(dropped, numeric)
    print(f"Routing gradient on {len(y):,} training tasks, seed {SEED}")
    print(f"  weights {w.round(3)}, cost {routing_cost(w, x, y):.4f}")
    print(f"  numeric gradient {numeric.round(4)}")
    print(f"  largest difference          {right:.1e}  {verdict(right)}")
    print(f"  largest, the 2 left out     {wrong:.1e}  {verdict(wrong)}")
    share = y.mean()
    flat = float(((y - share) ** 2).mean())
    print(f"  cost of always saying {share:.4f}: {flat:.4f}")
    return right < TOLERANCE <= wrong


def chain(fleet: Fleet, scaler: Scaler) -> bool:
    tasks = example_tasks(fleet)
    w = np.random.default_rng(SEED).normal(size=len(ROUTING_FEATURES))
    gaps: dict[str | None, list[float]] = {d: [] for d in (None, *DROPS)}
    sizes = []
    for task in tasks:
        table, target = candidate_rows(fleet, task, scaler)
        sizes.append(len(table))
        loss = partial(chain_loss, F=table, target=target)
        numeric = numeric_gradient(loss, w)
        for drop, found in gaps.items():
            ours = chain_gradient(w, table, target, drop)
            found.append(largest_difference(ours, numeric))
    print(f"Softmax chain on {len(tasks)} tasks, one per name, seed {SEED}")
    print(f"  weights {w.round(3)}")
    print(f"  candidate agents per task: {min(sizes)} to {max(sizes)}")
    right = max(gaps[None])
    print(f"  largest difference          {right:.1e}  {verdict(right)}")
    for drop in DROPS:
        low, high = min(gaps[drop]), max(gaps[drop])
        title = f"largest, {drop} left out"
        print(f"  {title:<28}{high:.1e}  {verdict(high)}")
        print(f"    smallest over the tasks   {low:.1e}  {verdict(low)}")
    # Demand a catch on every task.
    caught = all(min(gaps[drop]) >= TOLERANCE for drop in DROPS)
    return right < TOLERANCE and caught


def main() -> int:
    # Print plain numbers, no exponents.
    np.set_printoptions(suppress=True)
    path = fleet_db_path()
    ensure_fleet_db(path)
    rows, agents = read_rows(path)
    tables = split_tables(rows)
    data(tables)
    print()
    rules()
    print()
    routing_ok = routing(tables)
    print()
    chain_ok = chain(build_fleet(rows, agents), tables.scaler)
    # Fail unless both checks work.
    return 0 if routing_ok and chain_ok else 1


if __name__ == "__main__":
    sys.exit(main())
