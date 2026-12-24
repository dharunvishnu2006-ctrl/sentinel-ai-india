import json
import math
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import numpy as np

from src.db import DB_TIME
from src.queries import run, run_many

SEED = 2026
# Bump when generated data changes shape.
FLEET_SEED_VERSION = 3
FLEET_START = datetime(2026, 10, 19)
WEEKS = 8
TOTAL_S = WEEKS * 7 * 24 * 3600
FLEET_END = FLEET_START + timedelta(seconds=TOTAL_S)
FLEET_NOW = FLEET_END.strftime(DB_TIME)
STALL_S = TOTAL_S - 45 * 60

N_AGENTS = 200
N_RACKS = 20
N_MESSY = 8
N_ONGOING = 7
# B2: idle recruits and heartbeats.
N_RECRUITS = 6
N_SILENT = 4
UNKNOWN_IDS = (901, 902, 903)
BEAT_EVERY_S = 10 * 60
BEAT_WINDOW_S = 2 * 3600
KINDS = ("scanner", "profiler", "router", "responder", "auditor")

# Tune these two for ~3% breaches.
WAIT_MEDIAN_S = 6.0
RUN_SIGMA = 1.35

CAPABILITIES = {
    "scanner": ("scan", "triage", "port-map", "cve-match"),
    "profiler": ("profile", "schema", "drift", "sample"),
    "router": ("route", "balance", "retry", "dedupe"),
    "responder": ("contain", "notify", "ticket", "rollback"),
    "auditor": ("audit", "evidence", "policy", "report"),
}
TASK_NAMES = {
    "scanner": ("scan subnet", "triage alert", "map ports"),
    "profiler": ("profile dataset", "check drift", "infer schema"),
    "router": ("route batch", "rebalance queue", "retry delivery"),
    "responder": ("contain host", "notify owner", "open ticket"),
    "auditor": ("collect evidence", "check policy", "write report"),
}
SIGNALS = (
    "cpu_high",
    "memory_high",
    "latency_high",
    "errors_up",
    "disk_full",
    "heartbeat_missed",
)
NOTES = (
    "Upstream timeout on queue",
    "Health check failed, restarted",
    "Disk nearly full",
    "Error rate above baseline",
    "Heartbeat late, recovered",
    "Memory leak suspected",
    "Config drift detected",
)
CHOOSERS = ("least_load", "capability", "round_robin")
# B3: names that clash once cleaned.
N_CLASH = 3
# B3: recruits carry a version.
RECRUIT_NAMES = (
    "cloudshield-agent v2.3",
    "autopilot-agent v1.4",
    "CloudShield-Agent  v2.4",
    "autopilot-agent v1.10",
    "cloudshield-scanner v3.0",
    "autopilot-profiler v0.9",
)


@dataclass(frozen=True)
class FleetSize:
    tasks: int
    incidents: int
    outages: int


SIZES = {
    "standard": FleetSize(tasks=10_000, incidents=2_000, outages=12),
    "large": FleetSize(tasks=100_000, incidents=50_000, outages=60),
}


def stamp(seconds: float) -> str:
    return (FLEET_START + timedelta(seconds=int(seconds))).strftime(DB_TIME)


def _messy(name: str, style: int) -> str:
    # Mangle spacing and capitals deliberately.
    styles = (
        "  " + name,
        name.upper(),
        name + "  ",
        name.replace("-", " - ").title(),
        " " + name.upper() + " ",
        name.capitalize(),
        name.replace("-", "  -"),
        name.title() + " ",
    )
    return styles[style % len(styles)]


def _clash(name: str, style: int) -> str:
    # Mangle so cleaning restores it.
    styles = ("  " + name, name.upper(), name + "  ")
    return styles[style % len(styles)]


def _twin(agent_id: int, messy: set[int]) -> int:
    # Find a same-kind, tidy neighbour.
    for step in (-5, 5, -10, 10, -15, 15):
        other = agent_id + step
        if 1 <= other <= N_AGENTS and other not in messy:
            return other
    raise ValueError(f"no twin for agent {agent_id}")


def _agents(rng: np.random.Generator) -> list[dict[str, Any]]:
    ids = np.arange(1, N_AGENTS + 1)
    racks = rng.permutation(np.arange(N_AGENTS) % N_RACKS) + 1
    born = rng.integers(3600, 60 * 86400, N_AGENTS)
    messy = set(rng.choice(ids, N_MESSY, replace=False).tolist())
    clash = sorted(messy)[:N_CLASH]
    rows: list[dict[str, Any]] = []
    for i, agent_id in enumerate(ids.tolist()):
        kind = KINDS[i % len(KINDS)]
        if agent_id <= 5:
            boss = None
        elif agent_id <= 25:
            boss = int(rng.integers(1, 6))
        else:
            boss = int(rng.integers(6, 26))
        pool = CAPABILITIES[kind]
        caps = rng.choice(pool, int(rng.integers(2, 4)), replace=False)
        name = f"{kind}-{agent_id:03d}"
        if agent_id in clash:
            twin = _twin(agent_id, messy)
            twin_name = f"{kind}-{twin:03d}"
            name = _clash(twin_name, clash.index(agent_id))
        elif agent_id in messy:
            name = _messy(name, len(rows))
        rows.append(
            {
                "id": agent_id,
                "name": name,
                "kind": kind,
                "rack": f"rack-{int(racks[i]):02d}",
                "supervisor_id": boss,
                "capabilities": ",".join(sorted(caps.tolist())),
                "created_at": stamp(-int(born[i])),
            }
        )
    return rows


def _episodes(
    rng: np.random.Generator,
    agents: list[dict[str, Any]],
    size: FleetSize,
) -> dict[int, list[tuple[int, float, str]]]:
    # Collect rack outages and solo trouble.
    raw: dict[int, list[tuple[int, float, str]]] = {}
    for a in agents:
        raw[a["id"]] = []
    by_rack: dict[str, list[int]] = {}
    for a in agents:
        by_rack.setdefault(a["rack"], []).append(a["id"])
    racks = sorted(by_rack)
    for _ in range(size.outages):
        rack = racks[int(rng.integers(0, len(racks)))]
        start = int(rng.integers(0, STALL_S - 4 * 3600))
        length = int(rng.integers(20 * 60, 150 * 60))
        for agent_id in by_rack[rack]:
            jitter = int(rng.integers(0, 90))
            end = start + length + jitter
            raw[agent_id].append((start + jitter, end, "offline"))
    for agent_id in raw:
        for _ in range(int(rng.poisson(2.0))):
            start = int(rng.integers(0, STALL_S - 4 * 3600))
            length = int(rng.integers(10 * 60, 240 * 60))
            raw[agent_id].append((start, start + length, "degraded"))
    ongoing = rng.choice(list(raw), N_ONGOING, replace=False)
    for agent_id in ongoing.tolist():
        start = int(rng.integers(TOTAL_S - 6 * 3600, TOTAL_S - 3600))
        status = "offline" if rng.random() < 0.4 else "degraded"
        raw[agent_id].append((start, math.inf, status))
    kept: dict[int, list[tuple[int, float, str]]] = {}
    for agent_id, spans in raw.items():
        kept[agent_id] = []
        last_end: float = -math.inf
        for span in sorted(spans):
            if span[0] > last_end:
                kept[agent_id].append(span)
                last_end = span[1]
    return kept


def _history(
    agents: list[dict[str, Any]],
    episodes: dict[int, list[tuple[int, float, str]]],
) -> list[dict[str, Any]]:
    # Turn episodes into SCD-2 rows.
    rows: list[dict[str, Any]] = []
    for a in agents:
        changes: list[tuple[str, str]] = [("active", a["created_at"])]
        for start, end, status in episodes[a["id"]]:
            changes.append((status, stamp(start)))
            if end != math.inf:
                changes.append(("active", stamp(end)))
        for i, (status, since) in enumerate(changes):
            last = i == len(changes) - 1
            rows.append(
                {
                    "agent_id": a["id"],
                    "status": status,
                    "valid_from": since,
                    "valid_to": None if last else changes[i + 1][1],
                    "is_current": 1 if last else 0,
                }
            )
    return rows


def _tasks(
    rng: np.random.Generator,
    agents: list[dict[str, Any]],
    episodes: dict[int, list[tuple[int, float, str]]],
    size: FleetSize,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    hours = TOTAL_S // 3600
    hour = np.arange(hours)
    daily = 1 + 0.5 * np.sin(2 * np.pi * ((hour % 24) - 9) / 24)
    burst = rng.gamma(1.5, 1 / 1.5, hours)
    weight = daily * burst
    counts = rng.poisson(size.tasks * weight / weight.sum())
    total = int(counts.sum())
    offsets = rng.integers(0, 3600, total)
    created = np.sort(np.repeat(hour * 3600, counts) + offsets)
    # Slow queues down in busy hours.
    crowd = counts / counts.mean()
    congestion = 1 + np.maximum(0.0, crowd - 1.5) * 2.0
    hour_of = created // 3600

    busy = rng.gamma(2.0, 1.0, N_AGENTS)
    pick = rng.choice(N_AGENTS, total, p=busy / busy.sum())
    run_median = np.exp(rng.normal(math.log(14), 0.45, N_AGENTS))
    slow = rng.choice(N_AGENTS, 6, replace=False)
    run_median[slow] *= 3
    mix = [0.1, 0.2, 0.4, 0.2, 0.1]
    urgency = rng.choice(np.arange(1, 6), total, p=mix)
    wait = np.exp(rng.normal(math.log(WAIT_MEDIAN_S), 1.0, total))
    wait = np.ceil(wait * congestion[hour_of])
    run = run_median[pick] * np.exp(rng.normal(0.0, RUN_SIGMA, total))
    run = np.maximum(1, np.ceil(run))
    start = created + wait
    finish = start + run

    down = np.zeros(total, dtype=bool)
    for agent_id, spans in episodes.items():
        mine = pick == agent_id - 1
        for s, e, status in spans:
            if status == "offline":
                down |= mine & (created >= s) & (created < e)
    flaky = rng.random(total) < 0.01
    fail_after = rng.integers(2, 30, total)
    name_pick = rng.integers(0, 3, total)
    load = rng.beta(2, 5, total)
    noise = np.exp(rng.normal(0, 0.2, total))
    success = rng.beta(30, 1.5, total)
    cap_match = rng.random(total) < 0.92
    chooser = rng.choice(len(CHOOSERS), total, p=[0.5, 0.3, 0.2])

    tasks: list[dict[str, Any]] = []
    routes: list[dict[str, Any]] = []
    for i in range(total):
        a = agents[int(pick[i])]
        made = stamp(created[i])
        if down[i]:
            status = "failed"
            began = stamp(created[i] + 1)
            ended = stamp(created[i] + 1 + fail_after[i])
        elif start[i] >= STALL_S:
            status, began, ended = "queued", None, None
        elif finish[i] >= TOTAL_S:
            status, began, ended = "running", stamp(start[i]), None
        else:
            status = "failed" if flaky[i] else "done"
            began, ended = stamp(start[i]), stamp(finish[i])
        tasks.append(
            {
                "id": i + 1,
                "agent_id": a["id"],
                "urgency": int(urgency[i]),
                "name": TASK_NAMES[a["kind"]][int(name_pick[i])],
                "status": status,
                "created_at": made,
                "started_at": began,
                "finished_at": ended,
            }
        )
        avg_ms = run_median[int(pick[i])] * 1000 * noise[i]
        routes.append(
            {
                "task_id": i + 1,
                "agent_id": a["id"],
                "load": round(float(load[i]), 3),
                "avg_ms": round(float(avg_ms), 1),
                "success_rate": round(float(success[i]), 3),
                "cap_match": int(cap_match[i]),
                "chosen_by": CHOOSERS[int(chooser[i])],
                "at": made,
            }
        )
    return tasks, routes


def _signals(rng: np.random.Generator, forced: str | None) -> str:
    k = int(rng.integers(3, 6))
    names = rng.choice(SIGNALS, k, replace=False).tolist()
    if forced and forced not in names:
        names[0] = forced
    found = {n: int(rng.random() < 0.4) for n in names}
    if forced:
        found[forced] = 1
    return json.dumps(found, sort_keys=True)


def _incidents(
    rng: np.random.Generator,
    agents: list[dict[str, Any]],
    episodes: dict[int, list[tuple[int, float, str]]],
    size: FleetSize,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    racks = {a["id"]: a["rack"] for a in agents}
    for agent_id, spans in episodes.items():
        for s, _, status in spans:
            if status != "offline":
                continue
            rows.append(
                {
                    "agent_id": agent_id,
                    "opened_at": stamp(s + int(rng.integers(0, 120))),
                    "severity": int(rng.integers(3, 5)),
                    "signals": _signals(rng, "heartbeat_missed"),
                    "notes": f"{racks[agent_id]} went dark",
                }
            )
    extra = max(0, size.incidents - len(rows))
    weight = rng.gamma(1.5, 1.0, N_AGENTS)
    who = rng.choice(N_AGENTS, extra, p=weight / weight.sum())
    when = rng.integers(0, TOTAL_S, extra)
    severity = rng.choice(np.arange(1, 5), extra, p=[0.4, 0.3, 0.2, 0.1])
    note = rng.integers(0, len(NOTES), extra)
    for i in range(extra):
        rows.append(
            {
                "agent_id": agents[int(who[i])]["id"],
                "opened_at": stamp(when[i]),
                "severity": int(severity[i]),
                "signals": _signals(rng, None),
                "notes": NOTES[int(note[i])],
            }
        )
    rows.sort(key=lambda r: (r["opened_at"], r["agent_id"]))
    return rows


def _recruits(rng: np.random.Generator) -> list[dict[str, Any]]:
    # Add new agents with no tasks.
    rows: list[dict[str, Any]] = []
    for i in range(N_AGENTS, N_AGENTS + N_RECRUITS):
        agent_id = i + 1
        kind = KINDS[i % len(KINDS)]
        caps = rng.choice(CAPABILITIES[kind], 2, replace=False)
        days = int(rng.integers(1, 6))
        rows.append(
            {
                "id": agent_id,
                "name": RECRUIT_NAMES[i - N_AGENTS],
                "kind": kind,
                "rack": f"rack-{int(rng.integers(1, N_RACKS + 1)):02d}",
                "supervisor_id": int(rng.integers(6, 26)),
                "capabilities": ",".join(sorted(caps.tolist())),
                "created_at": stamp(TOTAL_S - days * 86400),
            }
        )
    return rows


def _recruit_history(
    recruits: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    # Mark every recruit currently active.
    return [
        {
            "agent_id": r["id"],
            "status": "active",
            "valid_from": r["created_at"],
            "valid_to": None,
            "is_current": 1,
        }
        for r in recruits
    ]


def _heartbeats(
    rng: np.random.Generator,
    agents: list[dict[str, Any]],
    episodes: dict[int, list[tuple[int, float, str]]],
) -> list[dict[str, Any]]:
    # Beat until an ongoing outage starts.
    picked = rng.choice(N_AGENTS, N_SILENT, replace=False) + 1
    silent = set(picked.tolist())
    ticks = range(TOTAL_S - BEAT_WINDOW_S, TOTAL_S, BEAT_EVERY_S)
    rows: list[dict[str, Any]] = []
    for a in agents:
        if a["id"] in silent:
            continue
        stop: float = TOTAL_S
        for start, end, status in episodes.get(a["id"], []):
            if end == math.inf and status == "offline":
                stop = start
        for tick in ticks:
            at = tick + int(rng.integers(0, 60))
            if at < stop:
                rows.append({"agent_id": a["id"], "at": stamp(at)})
    for agent_id in UNKNOWN_IDS:
        for tick in ticks[-3:]:
            at = tick + int(rng.integers(0, 60))
            rows.append({"agent_id": agent_id, "at": stamp(at)})
    rows.sort(key=lambda r: (r["at"], r["agent_id"]))
    return rows


def seed(
    conn: sqlite3.Connection,
    size: str = "standard",
    seed: int = SEED,
) -> None:
    # Fill an empty schema; caller commits.
    shape = SIZES[size]
    rng = np.random.default_rng(seed)
    agents = _agents(rng)
    episodes = _episodes(rng, agents, shape)
    history = _history(agents, episodes)
    tasks, routes = _tasks(rng, agents, episodes, shape)
    incidents = _incidents(rng, agents, episodes, shape)
    # Draw B2 rows from a second stream.
    extra = np.random.default_rng(seed + 1)
    recruits = _recruits(extra)
    agents = agents + recruits
    history = history + _recruit_history(recruits)
    beats = _heartbeats(extra, agents, episodes)
    events = [
        {
            "agent_id": h["agent_id"],
            "kind": "status_change",
            "payload": h["status"],
            "at": h["valid_from"],
        }
        for h in history
    ]
    run_many(conn, "insert_agent", agents)
    run(conn, "fill_region")
    run_many(conn, "insert_status", history)
    run_many(conn, "insert_event", events)
    run_many(conn, "insert_task", tasks)
    run_many(conn, "insert_routing", routes)
    run_many(conn, "insert_incident", incidents)
    run_many(conn, "insert_heartbeat", beats)
    run(conn, "set_seed_version", version=str(FLEET_SEED_VERSION))
    # Index notes; no triggers until B5.
    run(conn, "rebuild_notes_fts")
