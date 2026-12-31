"""Agents and tasks as vectors: which agent suits a task (v2 B6).

A task vector describes the ideal agent for that task. Cosine
compares directions; Euclidean compares positions. The weights are
set by hand in src/routing_data.py, not fitted.
"""

import math
from dataclasses import dataclass

import numpy as np

from src.routing_advanced import dijkstra
from src.routing_data import (
    FEATURES,
    TASK_NEEDS,
    URGENCIES,
    Fleet,
    ideal_features,
    need_flags,
)

Ranking = list[tuple[int, float]]
METHODS = ("cosine", "euclidean")


@dataclass(frozen=True)
class Disagreement:
    name: str
    urgency: int
    first: int
    second: int


def dot(a: np.ndarray, b: np.ndarray) -> float:
    # Multiply (n,) by (n,), then add.
    if a.shape != b.shape:
        raise ValueError(f"shapes differ: {a.shape} and {b.shape}")
    return float(np.sum(a * b))


def magnitude(a: np.ndarray) -> float:
    return math.sqrt(dot(a, a))


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    size = magnitude(a) * magnitude(b)
    if size == 0:
        raise ValueError("a zero vector has no direction")
    return dot(a, b) / size


def euclidean(a: np.ndarray, b: np.ndarray) -> float:
    return magnitude(a - b)


def agent_vector(fleet: Fleet, agent_id: int) -> np.ndarray:
    # Join (7,) and (20,) into (27,).
    i = fleet.agent_ids.index(agent_id)
    return np.concatenate([fleet.scaled[i], fleet.flags[i]])


def task_vector(name: str, urgency: int) -> np.ndarray:
    # Join (7,) and (20,) into (27,).
    return np.concatenate([ideal_features(urgency), need_flags(name)])


def capable_agents(fleet: Fleet, name: str) -> list[int]:
    # Keep agents owning the tag.
    needed = need_flags(name)
    pairs = zip(fleet.agent_ids, fleet.flags)
    return [i for i, owned in pairs if dot(owned, needed) > 0]


def rank_agents(
    fleet: Fleet,
    name: str,
    urgency: int,
    by: str = "cosine",
) -> Ranking:
    # Put best first, ties by id.
    if by not in METHODS:
        raise ValueError(f"unknown method: {by}")
    task = task_vector(name, urgency)
    scored: Ranking = []
    for agent_id in capable_agents(fleet, name):
        agent = agent_vector(fleet, agent_id)
        if by == "cosine":
            scored.append((agent_id, cosine_similarity(agent, task)))
        else:
            scored.append((agent_id, euclidean(agent, task)))
    # High cosine wins; low distance wins.
    sign = -1 if by == "cosine" else 1
    return sorted(scored, key=lambda pair: (sign * pair[1], pair[0]))


def best_agent_for(fleet: Fleet, name: str, urgency: int) -> int | None:
    ranking = rank_agents(fleet, name, urgency)
    return ranking[0][0] if ranking else None


def top_agents_for(
    fleet: Fleet,
    name: str,
    urgency: int,
    n: int,
) -> Ranking:
    if n <= 0:
        return []
    return rank_agents(fleet, name, urgency)[:n]


def nearest_by_latency(fleet: Fleet, name: str) -> int | None:
    # Reuse v1.1 Dijkstra on latency.
    column = FEATURES.index("avg_ms")
    graph: dict[str, dict[str, float]] = {"Sentinel": {}, "Target": {}}
    found: dict[str, int] = {}
    for agent_id in capable_agents(fleet, name):
        node = f"agent-{agent_id:03d}"
        row = fleet.agent_ids.index(agent_id)
        found[node] = agent_id
        graph["Sentinel"][node] = float(fleet.raw[row, column])
        graph[node] = {"Target": 0.0}
    path, _ = dijkstra(graph, "Sentinel", "Target")
    return found[path[1]] if path else None


def task_types() -> list[tuple[str, int]]:
    # List 15 names x 5 urgencies.
    return [(name, u) for name in TASK_NEEDS for u in URGENCIES]


def method_disagreements(fleet: Fleet) -> list[Disagreement]:
    # Compare cosine and Euclidean winners.
    found = []
    for name, urgency in task_types():
        cosine = rank_agents(fleet, name, urgency, "cosine")
        distance = rank_agents(fleet, name, urgency, "euclidean")
        if cosine and cosine[0][0] != distance[0][0]:
            pair = (cosine[0][0], distance[0][0])
            found.append(Disagreement(name, urgency, *pair))
    return found


def latency_disagreements(fleet: Fleet) -> list[Disagreement]:
    # Compare our choice with v1.1.
    found = []
    for name, urgency in task_types():
        ours = best_agent_for(fleet, name, urgency)
        nearest = nearest_by_latency(fleet, name)
        if ours is None or nearest is None:
            continue
        if ours != nearest:
            found.append(Disagreement(name, urgency, ours, nearest))
    return found


def rank_unscaled(
    fleet: Fleet,
    name: str,
    urgency: int,
) -> tuple[Ranking, float]:
    # Rank in real units, unscaled.
    ideal = fleet.scaler.inverse(ideal_features(urgency))
    ms = FEATURES.index("avg_ms")
    ranking: Ranking = []
    from_ms = total = 0.0
    for agent_id in capable_agents(fleet, name):
        gap = fleet.raw[fleet.agent_ids.index(agent_id)] - ideal
        ranking.append((agent_id, magnitude(gap)))
        from_ms += float(gap[ms] ** 2)
        total += dot(gap, gap)
    ranking.sort(key=lambda pair: (pair[1], pair[0]))
    # Return avg_ms's share of distance.
    return ranking, from_ms / total if total else 0.0
