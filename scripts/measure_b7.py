"""Measure B7: every slope against its numeric estimate."""

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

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
    RoutingTables,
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


def main() -> int:
    # Print plain numbers, no exponents.
    np.set_printoptions(suppress=True)
    path = fleet_db_path()
    ensure_fleet_db(path)
    tables = split_tables(read_rows(path)[0])
    data(tables)
    print()
    rules()
    print()
    # Fail unless the check works.
    return 0 if routing(tables) else 1


if __name__ == "__main__":
    sys.exit(main())
