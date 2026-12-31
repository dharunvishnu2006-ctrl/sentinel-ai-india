"""Measure B6: rankings, score matrix, fleet map and capacity."""

import statistics
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any, Callable

import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.balance import (  # noqa: E402
    TOTALS,
    Patterns,
    capacity_table,
    hour_patterns,
    patterns_needed,
    rebuild,
    rebuild_error,
    solve_by_inverse,
    solve_capacity,
    training_totals,
)
from src.bootstrap import ensure_fleet_db  # noqa: E402
from src.db import fleet_db_path  # noqa: E402
from src.fleet_seed import FLEET_NOW, SEED, TASK_NAMES  # noqa: E402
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
from src.pca import (  # noqa: E402
    PCA,
    fit_pca,
    most_distant,
    project,
    unit_features,
)
from src.routing_data import (  # noqa: E402
    FEATURES,
    Fleet,
    held_out_start,
    hour_counts,
    load_fleet,
)
from src.vectors import (  # noqa: E402
    Disagreement,
    best_agent_for,
    cosine_similarity,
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
SHARE = 0.9
SYSTEM_SIZE = 300
SOLVE_REPEATS = 50
# Move twin rows this little.
NUDGE = 1e-9

CHARTS = ROOT / "docs" / "charts"
# Pick inks for both backgrounds.
INK = "#7d7d7d"
BLUE = "#257de0"
ORANGE = "#e76624"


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


def fleet_map(fleet: Fleet) -> None:
    values = unit_features(fleet)
    pca = fit_pca(values)
    points = project(values, pca)
    print("Fleet map: 7 scaled features to 2D")
    print(f"  variance kept per axis {pca.ratio.round(3)}")
    print(f"  kept in 2D: {pca.ratio[:2].sum():.1%}")
    for i in range(2):
        order = np.argsort(-np.abs(pca.axes[:, i]))[:3]
        parts = [f"{FEATURES[j]} {pca.axes[j, i]:+.2f}" for j in order]
        print(f"  axis {i + 1} is mostly {', '.join(parts)}")
    far, gap = most_distant(fleet, values)
    print(f"  most distant, all 7: {label(fleet, far)}, {gap:.2f} std")
    flat, gap = most_distant(fleet, points)
    print(f"  most distant in 2D:  {label(fleet, flat)}, {gap:.2f} std")
    raw = fit_pca(fleet.raw)
    print(f"  not scaled: axis 1 keeps {raw.ratio[0]:.4%}")
    weight = raw.axes[FEATURES.index("avg_ms"), 0]
    print(f"    its avg_ms weight: {weight:.4f}")
    wrong = fit_pca(values, centre=False)
    mean = values.mean(axis=0)
    angle = cosine_similarity(wrong.axes[:, 0], mean)
    print(f"  not centred: axis 1 keeps {wrong.ratio[0]:.2%}")
    print(f"    cosine with the mean vector: {angle:.6f}")
    draw_map(fleet, pca, points, flat)


def capacity(fleet: Fleet) -> None:
    ids = fleet.agent_ids
    busy = sorted(ids, key=lambda i: (-fleet.tasks_seen(i), i))
    print("Capacity Ax = b: x = tasks per agent")
    cases = (
        ("their real training totals", 3, 3, 1.0),
        ("10% more tasks, other totals unchanged", 3, 4, 1.1),
        ("their real totals, more agents than totals", 5, 3, 1.0),
    )
    for title, n_agents, n_totals, growth in cases:
        chosen, totals = busy[:n_agents], TOTALS[:n_totals]
        b = training_totals(fleet, chosen, totals)
        b[0] *= growth
        answer = solve_capacity(capacity_table(fleet, chosen, totals), b)
        print(f"  {title}")
        print(f"    agents {chosen}, totals {', '.join(totals)}")
        print(f"    b = {b.round(1)}")
        ranks = f"rank A {answer.rank_a}, rank [A|b] {answer.rank_ab}"
        print(f"    {ranks}: {answer.verdict}")
        if answer.x is None or answer.misses is None:
            print(f"    {answer.free} unknowns are free, so no x is given")
            continue
        print(f"    x = {answer.x.round(2)}, usable: {answer.usable}")
        real = [fleet.tasks_seen(i) for i in chosen]
        print(f"    real task counts {real}")
        print(f"    A @ x - b = {answer.misses.round(3) + 0.0}")


def solve_or_inverse() -> None:
    # Compare on two made-up systems.
    rng = np.random.default_rng(SEED)
    easy = rng.normal(size=(SYSTEM_SIZE, SYSTEM_SIZE))
    near = easy.copy()
    near[1] = near[0] + NUDGE * rng.normal(size=SYSTEM_SIZE)
    true = rng.normal(size=SYSTEM_SIZE)
    print(f"solve or inverse, random {SYSTEM_SIZE} x {SYSTEM_SIZE}")
    for title, a in (("ordinary", easy), ("nearly singular", near)):
        b = a @ true
        print(f"  {title}, condition number {np.linalg.cond(a):.1e}")
        jobs = (
            ("solve", lambda a=a, b=b: np.linalg.solve(a, b)),
            ("inverse", lambda a=a, b=b: solve_by_inverse(a, b)),
        )
        for name, job in jobs:
            ms, x = median_ms(job, SOLVE_REPEATS)
            miss = np.linalg.norm(a @ x - b) / np.linalg.norm(b)
            error = np.linalg.norm(x - true) / np.linalg.norm(true)
            print(
                f"    {name:<8}{ms:7.3f} ms  miss {miss:.1e}"
                f"  error in x {error:.1e}"
            )


def hours(fleet: Fleet) -> None:
    counts = hour_counts(fleet)
    patterns = hour_patterns(counts)
    k = patterns_needed(patterns, SHARE)
    rebuilt = rebuild(patterns, k)
    print(f"SVD of agents x hour-of-day {counts.shape}")
    print(f"  k = {k} of 24 keeps {patterns.kept[k - 1]:.1%}")
    print(f"  k = {k - 1} keeps {patterns.kept[k - 2]:.1%}")
    print(f"  first pattern alone keeps {patterns.kept[0]:.1%}")
    print(f"  rebuild error {rebuild_error(counts, rebuilt):.1%}")
    typical = np.abs(counts - rebuilt).mean()
    print(f"  mean cell {counts.mean():.2f} tasks, off by {typical:.2f}")
    numbers = (counts.shape[0] + 24 + 1) * k
    print(f"  numbers stored: {numbers:,} instead of {counts.size:,}")
    draw_patterns(patterns, k)


# --- Charts -----------------------------------------------------------


def style(ax: Any, title: str, x: str, y: str) -> None:
    # Keep axes quiet, text readable.
    ax.set_title(title, color=INK, loc="left", fontsize=11)
    ax.set_xlabel(x, color=INK)
    ax.set_ylabel(y, color=INK)
    ax.tick_params(colors=INK, length=0)
    ax.grid(color=INK, linewidth=0.8, alpha=0.25)
    ax.set_axisbelow(True)
    for spine in ax.spines.values():
        spine.set_visible(False)


def save(fig: Any, name: str) -> None:
    CHARTS.mkdir(parents=True, exist_ok=True)
    path = CHARTS / name
    fig.tight_layout()
    fig.savefig(path, dpi=150, transparent=True)
    plt.close(fig)
    print(f"  chart: {path.relative_to(ROOT).as_posix()}")


def draw_map(fleet: Fleet, pca: PCA, points: np.ndarray, far: int) -> None:
    fig, ax = plt.subplots(figsize=(7.5, 5))
    row = fleet.agent_ids.index(far)
    rest = np.arange(len(points)) != row
    ax.scatter(*points[rest].T, s=34, color=BLUE, alpha=0.6, linewidth=0)
    ax.scatter(*points[row], s=70, color=ORANGE, linewidth=0)
    ax.annotate(
        label(fleet, far),
        points[row],
        xytext=(-10, 0),
        textcoords="offset points",
        ha="right",
        va="center",
        color=INK,
    )
    kept = pca.ratio[:2]
    title = f"{len(points)} agents in 2D, {kept.sum():.0%} of variance kept"
    shares = [f"{r:.0%} of variance" for r in kept]
    axes = (f"Axis 1 ({shares[0]})", f"Axis 2 ({shares[1]})")
    style(ax, title, *axes)
    save(fig, "b6_fleet_map.png")


def draw_patterns(patterns: Patterns, k: int) -> None:
    fig, ax = plt.subplots(figsize=(7.5, 4.5))
    kept = patterns.kept * 100
    ax.plot(np.arange(1, 25), kept, color=BLUE, linewidth=2)
    ax.axhline(SHARE * 100, color=INK, linewidth=1.5, dashes=(6, 4))
    line = f"{SHARE:.0%} kept"
    ax.text(24, SHARE * 100 - 1, line, color=INK, ha="right", va="top")
    ax.scatter(k, kept[k - 1], s=70, color=ORANGE, linewidth=0, zorder=3)
    ax.annotate(
        f"k = {k}",
        (k, kept[k - 1]),
        xytext=(0, 9),
        textcoords="offset points",
        ha="center",
        color=INK,
    )
    ax.set_ylim(0, 105)
    ax.set_xticks([1, 4, 8, 12, 16, 20, 24])
    title = "Patterns needed to rebuild the agents x hour table"
    style(ax, title, "Patterns kept (k)", "Squared counts kept (%)")
    save(fig, "b6_svd_kept.png")


def draw_scaling(fleet: Fleet) -> None:
    # Plot distance against speed twice.
    name, urgency = EXAMPLE
    ms = FEATURES.index("avg_ms")
    unscaled, _ = rank_unscaled(fleet, name, urgency)
    scaled = rank_agents(fleet, name, urgency, "euclidean")
    fig, panels = plt.subplots(1, 2, figsize=(9.5, 4.5))
    titles = ("Not scaled: avg_ms decides", "Scaled: every feature counts")
    for ax, ranking, title in zip(panels, (unscaled, scaled), titles):
        rows = [fleet.agent_ids.index(i) for i, _ in ranking]
        x = fleet.raw[rows, ms] / 1000
        y = [score for _, score in ranking]
        ax.scatter(x, y, s=34, color=BLUE, alpha=0.7, linewidth=0)
        ax.scatter(x[0], y[0], s=70, color=ORANGE, linewidth=0)
        ax.annotate(
            f"best: agent {ranking[0][0]}",
            (x[0], y[0]),
            xytext=(10, -12),
            textcoords="offset points",
            color=INK,
        )
        ax.margins(y=0.12)
        style(ax, title, "Mean avg_ms (thousands)", "Distance to ideal")
    save(fig, "b6_scaling.png")


def main() -> int:
    # Print plain numbers, no exponents.
    np.set_printoptions(suppress=True)
    path = fleet_db_path()
    ensure_fleet_db(path)
    fleet = load_fleet(path)
    for section in (data, rankings, matrix, routing):
        section(fleet)
        print()
    fleet_map(fleet)
    draw_scaling(fleet)
    print()
    capacity(fleet)
    print()
    solve_or_inverse()
    print()
    hours(fleet)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
