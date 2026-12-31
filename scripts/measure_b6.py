"""Measure B6 Part A: features, rankings and the score matrix."""

import statistics
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any, Callable

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.bootstrap import ensure_fleet_db  # noqa: E402
from src.db import fleet_db_path  # noqa: E402
from src.fleet_seed import FLEET_NOW, TASK_NAMES  # noqa: E402
from src.matrix import (  # noqa: E402
    agent_matrix,
    apply_routing,
    best_agents,
    capable_mask,
    determinant,
    held_out_types,
    routing_shares,
    score_loop,
    score_matrix,
    task_matrix,
    undo_routing,
    with_twin,
)
from src.routing_data import (  # noqa: E402
    FEATURES,
    Fleet,
    held_out_start,
    load_fleet,
)
from src.vectors import (  # noqa: E402
    Disagreement,
    best_agent_for,
    latency_disagreements,
    method_disagreements,
    nearest_by_latency,
    rank_agents,
    rank_unscaled,
    task_types,
)

LOOP_REPEATS = 5
MATRIX_REPEATS = 200
EXAMPLE = ("map ports", 1)
TOP = 5
FEW_TASKS = 10
ROUTED_KIND = "scanner"


def median_ms(job: Callable[[], Any], repeats: int) -> tuple[float, Any]:
    # Time many runs, keep the median.
    timings = []
    result = None
    for _ in range(repeats):
        started = time.perf_counter()
        result = job()
        timings.append((time.perf_counter() - started) * 1000)
    return statistics.median(timings), result


def label(fleet: Fleet, agent_id: int) -> str:
    # Show training tasks beside agents.
    return f"agent {agent_id} ({fleet.tasks_seen(agent_id)} tasks)"


def data(fleet: Fleet) -> None:
    print(f"Held-out week: {held_out_start()} to {FLEET_NOW}")
    print(f"  training tasks: {len(fleet.train):,}")
    print(f"  held-out tasks: {len(fleet.held_out):,}")
    print(f"  agents with history: {len(fleet.agent_ids)}")
    print(f"  no history: {fleet.no_history}")
    thin = [i for i in fleet.agent_ids if fleet.tasks_seen(i) < FEW_TASKS]
    print(f"  under {FEW_TASKS} training tasks: {len(thin)} agents {thin}")
    print(f"  {'feature':<14}{'mean':>12}{'std':>12}   (training only)")
    for i, name in enumerate(FEATURES):
        mean, std = fleet.scaler.mean[i], fleet.scaler.std[i]
        print(f"  {name:<14}{mean:>12.3f}{std:>12.3f}")


def show_pairs(
    fleet: Fleet,
    found: list[Disagreement],
    names: tuple[str, str],
) -> None:
    # Print each different pair once.
    total = len(task_types())
    print(f"  they differ on {len(found)} of {total} task types")
    pairs: dict[tuple[str, int, int], list[int]] = {}
    for d in found:
        pairs.setdefault((d.name, d.first, d.second), []).append(d.urgency)
    for (task, first, second), urgencies in pairs.items():
        which = ",".join(str(u) for u in urgencies)
        print(f"    {task} (urgency {which}):")
        print(f"      {names[0]} {label(fleet, first)}")
        print(f"      {names[1]} {label(fleet, second)}")


def rankings(fleet: Fleet) -> None:
    name, urgency = EXAMPLE
    print(f"Top {TOP} for '{name}', urgency {urgency}")
    for by in ("cosine", "euclidean"):
        print(f"  {by}, scaled:")
        for agent_id, score in rank_agents(fleet, name, urgency, by)[:TOP]:
            print(f"    {label(fleet, agent_id):<24}{score:>10.3f}")
    unscaled, share = rank_unscaled(fleet, name, urgency)
    print("  euclidean, NOT scaled (avg_ms beside it):")
    ms = FEATURES.index("avg_ms")
    for agent_id, score in unscaled[:TOP]:
        value = fleet.raw[fleet.agent_ids.index(agent_id), ms]
        who = label(fleet, agent_id)
        print(f"    {who:<24}{score:>10.1f}{value:>10.1f}")
    print(f"  avg_ms makes {share:.4%} of the unscaled squared distance")
    print(f"  best_agent_for: {best_agent_for(fleet, name, urgency)}")
    print(f"  nearest by latency: {nearest_by_latency(fleet, name)}")
    print("Cosine and Euclidean")
    found = method_disagreements(fleet)
    show_pairs(fleet, found, ("cosine:   ", "euclidean:"))
    print("Cosine and v1.1 Dijkstra on latency")
    found = latency_disagreements(fleet)
    show_pairs(fleet, found, ("cosine:   ", "latency:  "))


def matrix(fleet: Fleet) -> None:
    tasks = held_out_types(fleet)
    a, t = agent_matrix(fleet), task_matrix(tasks)
    print(f"Score matrix: A {a.shape} @ T.T {t.T.shape}")
    loop_ms, slow = median_ms(lambda: score_loop(a, t), LOOP_REPEATS)
    fast_ms, fast = median_ms(lambda: score_matrix(a, t), MATRIX_REPEATS)
    print(f"  S {fast.shape}, same answer: {np.allclose(slow, fast)}")
    print(f"  nested loop {loop_ms:10.2f} ms (median of {LOOP_REPEATS})")
    print(f"  A @ T.T     {fast_ms:10.3f} ms (median of {MATRIX_REPEATS})")
    print(f"  ratio {loop_ms / fast_ms:,.0f}x")
    if not np.allclose(slow, fast):
        raise SystemExit("loop and matrix disagree")
    mask = capable_mask(fleet, tasks)
    winners = best_agents(fast, mask, fleet.agent_ids)
    chosen = Counter(w for w in winners if w is not None)
    print(f"  tasks with no capable agent: {winners.count(None)}")
    print(f"  {len(chosen)} agents share {len(tasks):,} wins; top {TOP}:")
    for agent_id, n in chosen.most_common(TOP):
        print(f"    {label(fleet, agent_id):<24}{n:>6} wins")
    cosine = {task: best_agent_for(fleet, *task) for task in task_types()}
    same = sum(cosine[task] == w for task, w in zip(tasks, winners))
    print(f"  dot product agrees with cosine on {same:,} tasks")


def routing(fleet: Fleet) -> None:
    # Use the three busiest scanners.
    names = list(TASK_NAMES[ROUTED_KIND])
    ids = [i for i in fleet.agent_ids if fleet.kinds[i] == ROUTED_KIND]
    ids = sorted(ids, key=lambda i: (-fleet.tasks_seen(i), i))[:3]
    shares = routing_shares(fleet.train, ids, names)
    demand = np.array([100.0, 60.0, 40.0])
    loads = apply_routing(shares, demand)
    back = undo_routing(shares, loads)
    print(f"Routing matrix: agents {ids} x {names}")
    for agent_id, line in zip(ids, shares):
        print(f"  agent {agent_id:<5}" + "".join(f"{v:8.3f}" for v in line))
    print(f"  example demand {demand} -> loads {loads.round(2)}")
    print(f"  inverted back {back.round(6)}, det {determinant(shares):.6f}")
    square = fleet.scaled[:3, :3]
    print(f"  3 agents x 3 features: det {determinant(square):.6f}")
    twins = determinant(with_twin(square))
    print(f"  two identical agents:  det {twins:.1e}")


def main() -> int:
    path = fleet_db_path()
    ensure_fleet_db(path)
    fleet = load_fleet(path)
    for section in (data, rankings, matrix, routing):
        section(fleet)
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
