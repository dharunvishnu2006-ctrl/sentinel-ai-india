"""Score every agent against every task in one product (v2 B6).

A = agents x features, T = tasks x features, S = A @ T.T.
S holds plain dot products, so a long agent vector can beat one
that points the right way; src/vectors.py also has the cosine.
"""

from typing import Sequence

import numpy as np

from src.routing_data import Fleet, Row, ideal_features, need_flags

TaskType = tuple[str, int]


def agent_matrix(fleet: Fleet) -> np.ndarray:
    # Join (agents, 7) and (agents, 20).
    return np.hstack([fleet.scaled, fleet.flags])


def task_matrix(tasks: Sequence[TaskType]) -> np.ndarray:
    # Stack one (27,) row per task.
    rows = [
        np.concatenate([ideal_features(urgency), need_flags(name)])
        for name, urgency in tasks
    ]
    return np.array(rows)


def held_out_types(fleet: Fleet) -> list[TaskType]:
    # Use only facts known early.
    return [(r["name"], r["urgency"]) for r in fleet.held_out]


def score_matrix(a: np.ndarray, t: np.ndarray) -> np.ndarray:
    # (agents, 27) @ (27, tasks) -> (agents, tasks)
    return a @ t.T


def score_loop(a: np.ndarray, t: np.ndarray) -> np.ndarray:
    # Build the same (agents, tasks).
    agents, tasks = a.tolist(), t.tolist()
    scores = []
    for agent in agents:
        line = []
        for task in tasks:
            total = 0.0
            for k in range(len(agent)):
                total += agent[k] * task[k]
            line.append(total)
        scores.append(line)
    return np.array(scores)


def capable_mask(fleet: Fleet, tasks: Sequence[TaskType]) -> np.ndarray:
    needed = np.array([need_flags(name) for name, _ in tasks])
    # (agents, 20) @ (20, tasks) -> (agents, tasks)
    return fleet.flags @ needed.T > 0


def best_agents(
    scores: np.ndarray,
    capable: np.ndarray,
    agent_ids: Sequence[int],
) -> list[int | None]:
    # Hide agents lacking the tag.
    allowed = np.where(capable, scores, -np.inf)
    # Reduce (agents, tasks) to (tasks,).
    winners = allowed.argmax(axis=0)
    possible = capable.any(axis=0)
    pairs = zip(winners.tolist(), possible.tolist())
    return [agent_ids[w] if ok else None for w, ok in pairs]


def routing_shares(
    train: Sequence[Row],
    agent_ids: Sequence[int],
    names: Sequence[str],
) -> np.ndarray:
    # Count (agents, names) from training.
    counts = np.zeros((len(agent_ids), len(names)))
    for row in train:
        if row["agent_id"] in agent_ids and row["name"] in names:
            i = agent_ids.index(row["agent_id"])
            counts[i, names.index(row["name"])] += 1
    totals = counts.sum(axis=0)
    if (totals == 0).any():
        raise ValueError("a task name has no training tasks")
    # Make each column sum to one.
    return counts / totals


def apply_routing(shares: np.ndarray, demand: np.ndarray) -> np.ndarray:
    # (agents, names) @ (names,) -> (agents,)
    return shares @ demand


def undo_routing(shares: np.ndarray, loads: np.ndarray) -> np.ndarray:
    # (names, agents) @ (agents,) -> (names,)
    return np.linalg.inv(shares) @ loads


def with_twin(square: np.ndarray) -> np.ndarray:
    # Copy agent one over two.
    twin = square.copy()
    twin[1] = twin[0]
    return twin


def determinant(square: np.ndarray) -> float:
    # Reduce (n, n) to one number.
    return float(np.linalg.det(square))
