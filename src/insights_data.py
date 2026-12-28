import math
import sqlite3

from src.db import to_db_time
from src.queries import run

# Match the SQL recursion depth limit.
CHAIN_LIMIT = 10
MOVING_WINDOW = 7
# Need 4 runs for 3 rises.
DEGRADING_RUNS = 4
STATS_CHECK_STEP = "S26"


def idle_agents(conn: sqlite3.Connection) -> dict[str, list]:
    rows = run(conn, "idle_agents")
    return {
        "Agent": [r["name"] for r in rows],
        "Kind": [r["kind"] for r in rows],
        "Rack": [r["rack"] for r in rows],
        "Joined (UTC)": [to_db_time(r["created_at"]) for r in rows],
    }


def agent_choices(conn: sqlite3.Connection) -> dict[int, str]:
    return {r["id"]: r["name"] for r in run(conn, "agent_names")}


def delegation_chain(
    conn: sqlite3.Connection,
    agent_id: int,
) -> dict[str, list]:
    # Walk upward in one query.
    rows = run(conn, "delegation_chain", agent_id=agent_id)
    return {
        "Depth": [int(r["depth"]) for r in rows],
        "Agent": [r["name"] for r in rows],
        "Reports to": [r["supervisor_name"] or "-" for r in rows],
    }


def chain_python_loop(
    conn: sqlite3.Connection,
    agent_id: int,
) -> list[int]:
    # Issue one query per level.
    found: list[int] = []
    current: int | None = agent_id
    while current is not None and len(found) <= CHAIN_LIMIT:
        rows = run(conn, "supervisor_of", agent_id=current)
        if not rows:
            break
        found.append(int(rows[0]["id"]))
        current = rows[0]["supervisor_id"]
    return found


def leaderboard(conn: sqlite3.Connection) -> dict[str, list]:
    # Rank with DENSE_RANK, fastest first.
    rows = run(conn, "leaderboard")
    return {
        "Place": [int(r["place"]) for r in rows],
        "Agent": [r["name"] for r in rows],
        "Kind": [r["kind"] for r in rows],
        "Runs": [int(r["n_runs"]) for r in rows],
        "Avg run_time_s": [float(r["avg_run_time_s"]) for r in rows],
        "Slower than (% of fleet)": [int(r["slower_than_pct"]) for r in rows],
    }


def trend(conn: sqlite3.Connection, agent_id: int) -> dict[str, list]:
    rows = run(conn, "moving_avg_7", agent_id=agent_id)
    return {
        "Run": [int(r["run_no"]) for r in rows],
        "run_time_s": [int(r["run_time_s"]) for r in rows],
        f"{MOVING_WINDOW}-run average": [float(r["moving_avg_7_s"]) for r in rows],
    }


def degrading(conn: sqlite3.Connection) -> dict[str, list]:
    rows = run(conn, "degrading_agents")
    return {
        "Agent id": [int(r["agent_id"]) for r in rows],
        "Agent": [r["name"] for r in rows],
        "Last 4 runs (s)": [
            " < ".join(
                str(int(r[k])) for k in ("prev3", "prev2", "prev1", "last_run_time_s")
            )
            for r in rows
        ],
    }


def chance_odds() -> int:
    # Count orders; one rises throughout.
    return math.factorial(DEGRADING_RUNS)


def degrading_caption(conn: sqlite3.Connection) -> str:
    # Explain the rule's chance rate.
    rows = run(conn, "agents_with_min_runs", min_runs=DEGRADING_RUNS)
    eligible = int(rows[0]["n"])
    odds = chance_odds()
    expected = round(eligible / odds)
    return (
        f"Simple rule: the last {DEGRADING_RUNS - 1} runs each slower. "
        f"On random run times about 1 in {odds} agents trip it by "
        f"chance (about {expected} of {eligible}), so a flag here is a "
        "prompt to look, not a diagnosis. A statistical check arrives "
        f"in {STATS_CHECK_STEP}."
    )


def flagged_line(n_flagged: int) -> str:
    noun = "agent" if n_flagged == 1 else "agents"
    return f"{n_flagged} {noun} flagged by the rule, not diagnosed."


def default_agent(conn: sqlite3.Connection) -> int:
    # Prefer the first degrading agent.
    flagged = degrading(conn)["Agent id"]
    if flagged:
        return flagged[0]
    return min(agent_choices(conn))
