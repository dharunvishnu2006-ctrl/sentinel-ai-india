"""Capacity as Ax = b, and load patterns by SVD (v2 B6).

x = tasks given to each chosen agent. Each row of A is one total to
hit: task count, run seconds, wait seconds or breaches. The ranks
decide between one answer, no answer and many answers.
"""

from dataclasses import dataclass
from typing import Sequence

import numpy as np

from src.routing_data import BREACH_S, FEATURES, Fleet

ONE = "one answer"
NONE = "no answer"
MANY = "many answers"
TOTALS = ("task_count", "run_s", "wait_s", "breach_share")
# Treat smaller relative values as zero.
RTOL = 1e-9


@dataclass(frozen=True)
class Answer:
    verdict: str
    rank_a: int
    rank_ab: int
    free: int  # unknowns left undecided
    x: np.ndarray | None  # None when many answers fit
    misses: np.ndarray | None  # A @ x - b, one per total

    @property
    def usable(self) -> bool:
        # Refuse a negative task count.
        if self.verdict != ONE or self.x is None:
            return False
        return bool((self.x >= 0).all())


# --- Capacity ---------------------------------------------------------


def capacity_table(
    fleet: Fleet,
    agent_ids: Sequence[int],
    totals: Sequence[str],
) -> np.ndarray:
    # Build (totals, agents) per task.
    rows = [fleet.agent_ids.index(i) for i in agent_ids]
    lines = []
    for name in totals:
        if name not in TOTALS:
            raise ValueError(f"unknown total: {name}")
        if name == "task_count":
            # Count each task once.
            lines.append(np.ones(len(rows)))
        else:
            lines.append(fleet.raw[rows, FEATURES.index(name)])
    return np.array(lines)


def training_totals(
    fleet: Fleet,
    agent_ids: Sequence[int],
    totals: Sequence[str],
) -> np.ndarray:
    # Add up rows, not averages.
    mine = [r for r in fleet.train if r["agent_id"] in agent_ids]
    leads = [r["lead_s"] for r in mine if r["lead_s"] is not None]
    found = {
        "task_count": len(mine),
        "run_s": sum(r["run_s"] or 0 for r in mine),
        "wait_s": sum(r["wait_s"] or 0 for r in mine),
        "breach_share": sum(lead >= BREACH_S for lead in leads),
    }
    return np.array([float(found[name]) for name in totals])


def _even_rows(
    a: np.ndarray,
    b: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    # Scale rows so units compare.
    size = np.abs(np.column_stack([a, b])).max(axis=1)
    size = np.where(size > 0, size, 1.0)
    # (totals, agents) / (totals, 1) and (totals,) / (totals,)
    return a / size[:, None], b / size


def least_squares(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    # Split A into (m, r), (r,), (r, n).
    u, s, vt = np.linalg.svd(a, full_matrices=False)
    keep = s > RTOL * s[0]
    u, s, vt = u[:, keep], s[keep], vt[keep]
    # (n, r) @ ((r, m) @ (m,) / (r,)) -> (n,)
    return vt.T @ (u.T @ b / s)


def solve_capacity(a: np.ndarray, b: np.ndarray) -> Answer:
    even_a, even_b = _even_rows(a, b)
    both = np.column_stack([even_a, even_b])
    rank_a = int(np.linalg.matrix_rank(even_a, rtol=RTOL))
    rank_ab = int(np.linalg.matrix_rank(both, rtol=RTOL))
    totals, unknowns = a.shape
    free = unknowns - rank_a
    if rank_ab > rank_a:
        # Return the closest fit, labelled.
        x = least_squares(even_a, even_b)
        return Answer(NONE, rank_a, rank_ab, free, x, a @ x - b)
    if free > 0:
        # Never pick one by guessing.
        return Answer(MANY, rank_a, rank_ab, free, None, None)
    if totals == unknowns:
        # Solve (n, n) x (n,) = (n,).
        x = np.linalg.solve(even_a, even_b)
    else:
        x = least_squares(even_a, even_b)
    return Answer(ONE, rank_a, rank_ab, free, x, a @ x - b)


def solve_by_inverse(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    # Keep only for the comparison.
    # (n, n) @ (n,) -> (n,)
    return np.linalg.inv(a) @ b


# --- Hour-of-day patterns ---------------------------------------------


@dataclass(frozen=True)
class Patterns:
    u: np.ndarray  # (agents, 24)
    s: np.ndarray  # (24,), largest first
    vt: np.ndarray  # (24, 24)

    @property
    def kept(self) -> np.ndarray:
        # Share kept by first k.
        energy = self.s**2
        return np.cumsum(energy) / energy.sum()


def hour_patterns(counts: np.ndarray) -> Patterns:
    # Split (agents, 24) into patterns.
    return Patterns(*np.linalg.svd(counts, full_matrices=False))


def patterns_needed(patterns: Patterns, share: float = 0.9) -> int:
    # Find the smallest k reaching share.
    if not 0 < share <= 1:
        raise ValueError("share must be above 0, up to 1")
    enough = patterns.kept >= share - 1e-12
    return int(enough.argmax()) + 1


def rebuild(patterns: Patterns, k: int) -> np.ndarray:
    # (agents, k) * (k,) @ (k, 24) -> (agents, 24)
    return patterns.u[:, :k] * patterns.s[:k] @ patterns.vt[:k]


def rebuild_error(counts: np.ndarray, rebuilt: np.ndarray) -> float:
    # Compare total sizes, zero is perfect.
    gap = np.sqrt(((counts - rebuilt) ** 2).sum())
    return float(gap / np.sqrt((counts**2).sum()))
