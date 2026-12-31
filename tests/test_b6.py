"""B6 tests: fleet features, vectors and the score matrix."""

from collections import Counter

import numpy as np
import pytest

from src.fleet_seed import N_AGENTS, N_RECRUITS, TASK_NAMES
from src.matrix import (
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
from src.routing_data import (
    FEATURES,
    TAGS,
    TASK_NEEDS,
    Scaler,
    build_fleet,
    held_out_start,
    need_flags,
    read_rows,
    split_rows,
)
from src.vectors import (
    best_agent_for,
    capable_agents,
    cosine_similarity,
    dot,
    euclidean,
    magnitude,
    nearest_by_latency,
    rank_agents,
    rank_unscaled,
    task_types,
)

NOW = "2026-12-14 00:00:00"
CUTOFF = "2026-12-07 00:00:00"


@pytest.fixture(scope="module")
def source(fleet_db):
    return read_rows(fleet_db)


@pytest.fixture(scope="module")
def fleet(source):
    return build_fleet(*source)


def _row(created, started=None, finished=None):
    return {
        "created_at": created,
        "started_at": started,
        "finished_at": finished,
        "wait_s": 5,
        "run_s": 10,
        "lead_s": 15,
    }


# --- Data and the split -----------------------------------------------


def test_held_out_week_is_last_seven_days():
    assert held_out_start(NOW) == CUTOFF
    before = _row("2026-12-06 23:59:59")
    first = _row(CUTOFF)
    after = _row(NOW)
    train, held = split_rows([before, first, after], NOW)
    assert [r["created_at"] for r in train] == [before["created_at"]]
    assert held == [first]


def test_outcome_after_cutoff_is_hidden():
    late = _row("2026-12-06 23:59:00", "2026-12-06 23:59:05", CUTOFF)
    train, _ = split_rows([late], NOW)
    assert train[0]["wait_s"] == 5
    assert train[0]["run_s"] is None and train[0]["lead_s"] is None


def test_split_keeps_every_seeded_task(source, fleet):
    assert len(fleet.train) + len(fleet.held_out) == len(source[0])
    assert max(r["created_at"] for r in fleet.train) < CUTOFF
    assert min(r["created_at"] for r in fleet.held_out) >= CUTOFF


def test_scaling_uses_training_rows_only(source, fleet):
    rows, agents = source
    poisoned = []
    for row in rows:
        if row["created_at"] >= CUTOFF:
            row = {**row, "load": 1e6, "avg_ms": 1e9, "wait_s": 1e6}
        poisoned.append(row)
    other = build_fleet(poisoned, agents)
    assert np.array_equal(other.scaler.mean, fleet.scaler.mean)
    assert np.array_equal(other.scaler.std, fleet.scaler.std)
    assert np.array_equal(other.scaled, fleet.scaled)
    # Prove the poison would show.
    everything = build_fleet(poisoned, agents, "2026-12-21 00:00:00")
    assert not np.allclose(everything.scaler.mean, fleet.scaler.mean)


def test_scaled_columns_are_standard(fleet):
    assert np.allclose(fleet.scaled.mean(axis=0), 0)
    assert np.allclose(fleet.scaled.std(axis=0), 1)
    assert np.allclose(fleet.scaler.inverse(fleet.scaled), fleet.raw)


def test_constant_column_scales_to_zero():
    values = np.array([[1.0, 4.0], [3.0, 4.0]])
    scaled = Scaler.fit(values).transform(values)
    assert scaled.tolist() == [[-1.0, 0.0], [1.0, 0.0]]


def test_recruits_have_no_history(fleet):
    recruits = list(range(N_AGENTS + 1, N_AGENTS + N_RECRUITS + 1))
    assert fleet.no_history == recruits
    assert not set(recruits) & set(fleet.agent_ids)
    assert np.isfinite(fleet.raw).all()


def test_every_task_name_has_a_known_capability():
    seeded = {name for names in TASK_NAMES.values() for name in names}
    assert set(TASK_NEEDS) == seeded
    assert set(TASK_NEEDS.values()) <= set(TAGS)


# --- Vectors ----------------------------------------------------------


def test_vector_basics_by_hand():
    a, b = np.array([3.0, 4.0]), np.array([4.0, 3.0])
    assert dot(a, b) == 24
    assert magnitude(a) == 5
    assert cosine_similarity(a, b) == pytest.approx(24 / 25)
    assert euclidean(a, b) == pytest.approx(2**0.5)


def test_cosine_is_scale_invariant():
    a, b = np.array([1.0, -2.0, 3.0]), np.array([2.0, 0.5, 1.0])
    base = cosine_similarity(a, b)
    assert cosine_similarity(10 * a, b) == pytest.approx(base)
    assert euclidean(10 * a, b) != pytest.approx(euclidean(a, b))


def test_zero_vector_has_no_cosine():
    with pytest.raises(ValueError):
        cosine_similarity(np.zeros(3), np.ones(3))


def test_best_agent_has_the_capability(source, fleet):
    owned = {a["id"]: a["capabilities"].split(",") for a in source[1]}
    for name, urgency in task_types():
        best = best_agent_for(fleet, name, urgency)
        assert TASK_NEEDS[name] in owned[best]


def test_rankings_put_best_first(fleet):
    cosine = [s for _, s in rank_agents(fleet, "map ports", 1)]
    distance = rank_agents(fleet, "map ports", 1, "euclidean")
    assert cosine == sorted(cosine, reverse=True)
    assert [s for _, s in distance] == sorted(s for _, s in distance)


def test_latency_baseline_picks_lowest_avg_ms(fleet):
    ms = FEATURES.index("avg_ms")
    for name in TASK_NEEDS:
        ids = capable_agents(fleet, name)
        speeds = {i: fleet.raw[fleet.agent_ids.index(i), ms] for i in ids}
        assert nearest_by_latency(fleet, name) == min(ids, key=speeds.get)


def test_unscaled_ranking_follows_milliseconds(fleet):
    ms = FEATURES.index("avg_ms")
    ranking, share = rank_unscaled(fleet, "map ports", 1)
    assert share > 0.999
    speeds = [fleet.raw[fleet.agent_ids.index(i), ms] for i, _ in ranking]
    ideal = fleet.scaler.mean[ms] - 2 * fleet.scaler.std[ms]
    gaps = np.abs(np.array(speeds) - ideal)
    assert int(gaps.argmin()) == 0


# --- Matrix -----------------------------------------------------------


def test_matmul_matches_nested_loop(fleet):
    a = agent_matrix(fleet)
    t = task_matrix(held_out_types(fleet)[:60])
    assert a.shape == (200, 27) and t.shape == (60, 27)
    assert np.allclose(score_matrix(a, t), score_loop(a, t))


def test_argmax_winner_is_capable(fleet):
    tasks = task_types()
    scores = score_matrix(agent_matrix(fleet), task_matrix(tasks))
    mask = capable_mask(fleet, tasks)
    winners = best_agents(scores, mask, fleet.agent_ids)
    for column, ((name, _), winner) in enumerate(zip(tasks, winners)):
        assert winner in capable_agents(fleet, name)
        row = fleet.agent_ids.index(winner)
        assert scores[row, column] == scores[mask[:, column], column].max()


def test_no_capable_agent_gives_none():
    scores = np.array([[5.0, 1.0], [2.0, 9.0]])
    capable = np.array([[False, False], [True, False]])
    assert best_agents(scores, capable, [7, 8]) == [8, None]


def test_routing_matrix_inverts_back(fleet):
    names = list(TASK_NAMES["scanner"])
    counts = Counter(r["agent_id"] for r in fleet.train)
    busiest = [i for i, _ in counts.most_common()]
    ids = [i for i in busiest if fleet.kinds[i] == "scanner"][:3]
    shares = routing_shares(fleet.train, ids, names)
    assert np.allclose(shares.sum(axis=0), 1)
    demand = np.array([100.0, 60.0, 40.0])
    loads = apply_routing(shares, demand)
    assert loads.sum() == pytest.approx(demand.sum())
    assert np.allclose(undo_routing(shares, loads), demand)


def test_identical_agents_give_zero_determinant(fleet):
    square = fleet.scaled[:3, :3]
    assert abs(determinant(square)) > 1e-6
    assert determinant(with_twin(square)) == pytest.approx(0, abs=1e-12)
    with pytest.raises(np.linalg.LinAlgError):
        undo_routing(np.ones((2, 2)), np.ones(2))


def test_need_flags_rejects_unknown_task():
    assert need_flags("map ports").sum() == 1
    with pytest.raises(ValueError):
        need_flags("make tea")
