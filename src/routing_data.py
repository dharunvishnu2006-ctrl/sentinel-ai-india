"""The one place the maths modules get their data (v2 B6).

Training = tasks created before the held-out week. Held out = the
last 7 days before FLEET_NOW. Every mean and every scale here is
fitted on the training rows only.
Reads SQLite through src/db.py; SQL is in db/queries/routing.sql.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np

from src.db import DB_TIME, fleet_db_path, open_db
from src.fleet_seed import CAPABILITIES, FLEET_NOW
from src.queries import run

HELD_OUT_DAYS = 7
# Match the breaches_by_hour query limit.
BREACH_S = 300

FEATURES = (
    "load",
    "avg_ms",
    "success_rate",
    "run_s",
    "wait_s",
    "breach_share",
    "task_count",
)
# B7: inputs to the routing cost.
ROUTING_FEATURES = ("load", "avg_ms", "success_rate", "cap_match")
TAGS = tuple(tag for tags in CAPABILITIES.values() for tag in tags)

# Name the tag each task needs.
TASK_NEEDS = {
    "scan subnet": "scan",
    "triage alert": "triage",
    "map ports": "port-map",
    "profile dataset": "profile",
    "check drift": "drift",
    "infer schema": "schema",
    "route batch": "route",
    "rebalance queue": "balance",
    "retry delivery": "retry",
    "contain host": "contain",
    "notify owner": "notify",
    "open ticket": "ticket",
    "collect evidence": "evidence",
    "check policy": "policy",
    "write report": "report",
}
# Set by hand, not fitted. One unit is one standard deviation
# from the fleet mean; minus means lower is better.
IDEAL = {
    "load": -1.0,
    "avg_ms": -1.0,
    "success_rate": 1.0,
    "run_s": -1.0,
    "wait_s": -1.0,
    "breach_share": -1.0,
    "task_count": 0.0,
}
# Weigh speed more when urgent.
SPEED = ("avg_ms", "run_s", "wait_s")
URGENCIES = (1, 2, 3, 4, 5)

Row = Mapping[str, Any]


@dataclass(frozen=True)
class Scaler:
    mean: np.ndarray
    std: np.ndarray

    @classmethod
    def fit(cls, values: np.ndarray) -> "Scaler":
        # Reduce (agents, 7) to (7,).
        mean = values.mean(axis=0)
        std = np.sqrt(((values - mean) ** 2).mean(axis=0))
        # Keep constant columns at zero.
        return cls(mean, np.where(std > 0, std, 1.0))

    def transform(self, values: np.ndarray) -> np.ndarray:
        # Broadcast (agents, 7) with (7,).
        return (values - self.mean) / self.std

    def inverse(self, scaled: np.ndarray) -> np.ndarray:
        # Return scaled values to units.
        return scaled * self.std + self.mean


@dataclass(frozen=True)
class Fleet:
    agent_ids: list[int]
    no_history: list[int]
    kinds: dict[int, str]
    raw: np.ndarray  # (agents, 7), real units
    scaled: np.ndarray  # (agents, 7), scaled
    flags: np.ndarray  # (agents, 20), 0 or 1
    scaler: Scaler
    train: list[Row]
    held_out: list[Row]

    def tasks_seen(self, agent_id: int) -> int:
        # Count an agent's training tasks.
        row = self.agent_ids.index(agent_id)
        return int(self.raw[row, FEATURES.index("task_count")])


def held_out_start(now: str = FLEET_NOW) -> str:
    end = datetime.strptime(now, DB_TIME)
    return (end - timedelta(days=HELD_OUT_DAYS)).strftime(DB_TIME)


def split_rows(
    rows: Sequence[Row],
    now: str = FLEET_NOW,
) -> tuple[list[Row], list[Row]]:
    # Split on the creation time.
    start = held_out_start(now)
    train = [_known_by(r, start) for r in rows if r["created_at"] < start]
    held = [r for r in rows if start <= r["created_at"] < now]
    return train, held


def _known_by(row: Row, cutoff: str) -> Row:
    # Hide outcomes from after cutoff.
    seen = dict(row)
    if seen["started_at"] is None or seen["started_at"] >= cutoff:
        seen["wait_s"] = None
    if seen["finished_at"] is None or seen["finished_at"] >= cutoff:
        seen["run_s"] = seen["lead_s"] = None
    return seen


def _mean(rows: Sequence[Row], column: str) -> float:
    # Average the known values only.
    known = [r[column] for r in rows if r[column] is not None]
    return float(np.mean(known)) if known else float("nan")


def agent_features(rows: Sequence[Row]) -> list[float]:
    # Follow the order of FEATURES.
    leads = [r["lead_s"] for r in rows if r["lead_s"] is not None]
    late = [lead >= BREACH_S for lead in leads]
    return [
        _mean(rows, "load"),
        _mean(rows, "avg_ms"),
        _mean(rows, "success_rate"),
        _mean(rows, "run_s"),
        _mean(rows, "wait_s"),
        float(np.mean(late)) if late else float("nan"),
        float(len(rows)),
    ]


def build_fleet(
    rows: Sequence[Row],
    agents: Sequence[Row],
    now: str = FLEET_NOW,
) -> Fleet:
    # Split first, then average, then scale.
    train, held = split_rows(rows, now)
    by_agent: dict[int, list[Row]] = {a["id"]: [] for a in agents}
    for row in train:
        by_agent[row["agent_id"]].append(row)
    ids: list[int] = []
    missing: list[int] = []
    table: list[list[float]] = []
    flags: list[list[float]] = []
    for agent in agents:
        mine = by_agent[agent["id"]]
        values = agent_features(mine) if mine else [float("nan")]
        # Never invent a missing average.
        if np.isnan(values).any():
            missing.append(agent["id"])
            continue
        owned = set(agent["capabilities"].split(","))
        ids.append(agent["id"])
        table.append(values)
        flags.append([float(tag in owned) for tag in TAGS])
    if not ids:
        raise ValueError("no agent has training history")
    raw = np.array(table)
    scaler = Scaler.fit(raw)
    return Fleet(
        agent_ids=ids,
        no_history=missing,
        kinds={a["id"]: a["kind"] for a in agents},
        raw=raw,
        scaled=scaler.transform(raw),
        flags=np.array(flags),
        scaler=scaler,
        train=train,
        held_out=held,
    )


def read_rows(
    path: str | Path | None = None,
) -> tuple[list[Row], list[Row]]:
    # Return task rows and agents.
    with open_db(path or fleet_db_path()) as conn:
        rows: list[Row] = [dict(r) for r in run(conn, "routing_rows")]
        agents: list[Row] = [dict(r) for r in run(conn, "agent_flags")]
    return rows, agents


def load_fleet(path: str | Path | None = None) -> Fleet:
    return build_fleet(*read_rows(path))


# --- Routing table (B7) -----------------------------------------------


@dataclass(frozen=True)
class RoutingTables:
    train_x: np.ndarray  # (training tasks, 5)
    train_y: np.ndarray  # (training tasks,)
    held_x: np.ndarray  # (held-out tasks, 5)
    held_y: np.ndarray  # (held-out tasks,)
    scaler: Scaler  # four means, four deviations


def met_sla(row: Row, as_of: str) -> float | None:
    # Judge on time, not status.
    if row["lead_s"] is not None:
        return float(row["lead_s"] < BREACH_S)
    made = datetime.strptime(row["created_at"], DB_TIME)
    age = datetime.strptime(as_of, DB_TIME) - made
    # Return None while still undecided.
    return 0.0 if age.total_seconds() >= BREACH_S else None


def _labelled(
    rows: Sequence[Row],
    as_of: str,
) -> tuple[np.ndarray, np.ndarray]:
    # Keep rows with a known label.
    table: list[list[float]] = []
    labels: list[float] = []
    for row in rows:
        label = met_sla(row, as_of)
        if label is not None:
            table.append([float(row[f]) for f in ROUTING_FEATURES])
            labels.append(label)
    shape = (len(table), len(ROUTING_FEATURES))
    return np.array(table).reshape(shape), np.array(labels)


def with_ones(scaled: np.ndarray) -> np.ndarray:
    # Join (n, 1) and (n, 4).
    return np.hstack([np.ones((len(scaled), 1)), scaled])


def split_tables(
    rows: Sequence[Row],
    now: str = FLEET_NOW,
) -> RoutingTables:
    # Fit the scaler on training only.
    train, held = split_rows(rows, now)
    train_raw, train_y = _labelled(train, held_out_start(now))
    held_raw, held_y = _labelled(held, now)
    if not len(train_raw):
        raise ValueError("no training task has a known label")
    scaler = Scaler.fit(train_raw)
    return RoutingTables(
        train_x=with_ones(scaler.transform(train_raw)),
        train_y=train_y,
        held_x=with_ones(scaler.transform(held_raw)),
        held_y=held_y,
        scaler=scaler,
    )


def training_rows(
    path: str | Path | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    # Return X (n, 5), y (n,).
    tables = split_tables(read_rows(path)[0])
    return tables.train_x, tables.train_y


def held_out_rows(
    path: str | Path | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    # Scale with the training numbers.
    tables = split_tables(read_rows(path)[0])
    return tables.held_x, tables.held_y


def candidate_rows(
    fleet: Fleet,
    task: Row,
    scaler: Scaler,
) -> tuple[np.ndarray, int]:
    # List agents of the needed kind.
    kind = fleet.kinds[task["agent_id"]]
    ids = [a for a in fleet.agent_ids if fleet.kinds[a] == kind]
    rows = [fleet.agent_ids.index(a) for a in ids]
    if task["agent_id"] not in ids:
        raise ValueError(f"no history for agent {task['agent_id']}")
    columns = [FEATURES.index(f) for f in ROUTING_FEATURES[:3]]
    averages = fleet.raw[rows][:, columns]
    # Use the tag, not logged cap_match:
    # only the chosen agent has a log row.
    # (agents, 20) @ (20,) -> (agents,)
    owns = fleet.flags[rows] @ need_flags(task["name"])
    # Join (agents, 3) and (agents, 1).
    raw = np.hstack([averages, owns[:, None]])
    return scaler.transform(raw), ids.index(task["agent_id"])


def example_tasks(fleet: Fleet) -> list[Row]:
    # Take the first success per name.
    start = held_out_start()
    found: dict[str, Row] = {}
    for task in fleet.train:
        known = task["agent_id"] in fleet.agent_ids
        if known and met_sla(task, start) == 1:
            found.setdefault(task["name"], task)
    return [found[name] for name in TASK_NEEDS if name in found]


def hour_counts(fleet: Fleet) -> np.ndarray:
    # Count training tasks (agents, 24).
    counts = np.zeros((len(fleet.agent_ids), 24))
    rows = {agent_id: i for i, agent_id in enumerate(fleet.agent_ids)}
    for task in fleet.train:
        if task["agent_id"] in rows:
            hour = datetime.strptime(task["created_at"], DB_TIME).hour
            counts[rows[task["agent_id"]], hour] += 1
    return counts


def ideal_features(urgency: int) -> np.ndarray:
    # Double speed at urgency one.
    if urgency not in URGENCIES:
        raise ValueError(f"urgency must be 1 to 5, not {urgency}")
    speed = 1 + (5 - urgency) / 4
    weights = [IDEAL[f] * (speed if f in SPEED else 1.0) for f in FEATURES]
    return np.array(weights)


def need_flags(name: str) -> np.ndarray:
    # Mark the one needed tag.
    if name not in TASK_NEEDS:
        raise ValueError(f"unknown task name: {name}")
    return np.array([float(tag == TASK_NEEDS[name]) for tag in TAGS])
