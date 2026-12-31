"""B6 tests: features, vectors, matrix, fleet map and capacity."""

import ast
from collections import Counter
import numpy as np
import pytest

from src.balance import (
    MANY,
    NONE,
    ONE,
    TOTALS,
    capacity_table,
    hour_patterns,
    least_squares,
    patterns_needed,
    rebuild,
    rebuild_error,
    solve_by_inverse,
    solve_capacity,
    training_totals,
)
from src.db import ROOT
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
from src.pca import (
    covariance,
    fit_pca,
    most_distant,
    project,
    unit_features,
)
from src.routing_data import (
    FEATURES,
    TAGS,
    TASK_NEEDS,
    Scaler,
    build_fleet,
    held_out_start,
    hour_counts,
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
    top_agents_for,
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


# --- Fleet map --------------------------------------------------------


def test_pca_variance_ratio_sums_to_one(fleet):
    ratio = fit_pca(unit_features(fleet)).ratio
    assert ratio.sum() == pytest.approx(1)
    assert (np.diff(ratio) <= 0).all() and (ratio >= 0).all()


def test_pca_matches_numpy_cov(fleet):
    values = unit_features(fleet)
    ours = covariance(values - values.mean(axis=0))
    assert np.allclose(ours, np.cov(values, rowvar=False))
    # Variance along each axis agrees.
    pca = fit_pca(values)
    spread = project(values, pca, 7).var(axis=0)
    assert np.allclose(spread / spread.sum(), pca.ratio)


def test_pca_finds_a_known_line():
    points = np.array([[0.0, 0.0], [1.0, 2.0], [2.0, 4.0]]) + 50
    pca = fit_pca(points)
    assert pca.ratio == pytest.approx([1, 0])
    assert pca.axes[:, 0] == pytest.approx(np.array([1, 2]) / 5**0.5)


def test_skipping_centring_changes_first_axis(fleet):
    values = unit_features(fleet)
    mean = values.mean(axis=0)
    right = fit_pca(values).axes[:, 0]
    wrong = fit_pca(values, centre=False).axes[:, 0]
    # Uncentred, it points at the mean.
    assert abs(cosine_similarity(wrong, mean)) > 0.999
    assert abs(cosine_similarity(right, mean)) < 0.9


def test_most_distant_agent_is_furthest(fleet):
    agent_id, far = most_distant(fleet, fleet.scaled)
    row = fleet.agent_ids.index(agent_id)
    assert far == pytest.approx(magnitude(fleet.scaled[row]))
    assert far == pytest.approx(max(magnitude(v) for v in fleet.scaled))


# --- Capacity ---------------------------------------------------------


def _busiest(fleet, n):
    ids = fleet.agent_ids
    return sorted(ids, key=lambda i: (-fleet.tasks_seen(i), i))[:n]


def test_one_solution_recovers_task_counts(fleet):
    ids = _busiest(fleet, 3)
    a = capacity_table(fleet, ids, TOTALS[:3])
    answer = solve_capacity(a, training_totals(fleet, ids, TOTALS[:3]))
    assert answer.verdict == ONE and answer.usable
    assert np.allclose(answer.x, [fleet.tasks_seen(i) for i in ids])


def test_spare_equations_still_give_one_answer(fleet):
    ids = _busiest(fleet, 3)
    a = capacity_table(fleet, ids, TOTALS)
    answer = solve_capacity(a, training_totals(fleet, ids, TOTALS))
    assert (answer.verdict, answer.rank_a, answer.rank_ab) == (ONE, 3, 3)
    assert np.allclose(answer.x, [fleet.tasks_seen(i) for i in ids])


def test_no_solution_is_reported(fleet):
    ids = _busiest(fleet, 3)
    b = training_totals(fleet, ids, TOTALS)
    b[0] *= 1.1
    answer = solve_capacity(capacity_table(fleet, ids, TOTALS), b)
    assert answer.verdict == NONE and not answer.usable
    assert answer.rank_ab == answer.rank_a + 1
    assert np.abs(answer.misses).max() > 0.1
    # Refuse equal rows, different totals.
    clash = solve_capacity(np.ones((2, 2)), np.array([1.0, 2.0]))
    assert clash.verdict == NONE


def test_many_solutions_are_reported(fleet):
    ids = _busiest(fleet, 5)
    a = capacity_table(fleet, ids, TOTALS[:3])
    answer = solve_capacity(a, training_totals(fleet, ids, TOTALS[:3]))
    assert (answer.verdict, answer.free) == (MANY, 2)
    assert answer.x is None and not answer.usable


def test_negative_answer_is_not_usable():
    a = np.array([[1.0, 1.0], [1.0, 2.0]])
    answer = solve_capacity(a, np.array([1.0, 3.0]))
    assert answer.verdict == ONE
    assert answer.x == pytest.approx([-1, 2])
    assert not answer.usable


def test_least_squares_matches_numpy():
    rng = np.random.default_rng(2026)
    a, b = rng.normal(size=(8, 3)), rng.normal(size=8)
    expected = np.linalg.lstsq(a, b, rcond=None)[0]
    assert np.allclose(least_squares(a, b), expected)
    # Repeat a column: rank drops.
    a = np.column_stack([a, a[:, 0]])
    expected = np.linalg.lstsq(a, b, rcond=None)[0]
    assert np.allclose(least_squares(a, b), expected)


def test_inverse_agrees_on_an_easy_system():
    a, b = np.array([[2.0, 1.0], [1.0, 3.0]]), np.array([3.0, 5.0])
    assert np.allclose(solve_by_inverse(a, b), solve_capacity(a, b).x)


# --- Hour-of-day patterns ---------------------------------------------


def test_hour_counts_cover_training_tasks(fleet):
    counts = hour_counts(fleet)
    assert counts.shape == (200, 24)
    assert counts.sum() == len(fleet.train)
    assert counts[0].sum() == fleet.tasks_seen(fleet.agent_ids[0])


def test_svd_k_is_smallest_that_keeps_90(fleet):
    counts = hour_counts(fleet)
    patterns = hour_patterns(counts)
    k = patterns_needed(patterns)
    assert patterns.kept[k - 1] >= 0.9 > patterns.kept[k - 2]
    error = rebuild_error(counts, rebuild(patterns, k))
    assert error == pytest.approx((1 - patterns.kept[k - 1]) ** 0.5)
    assert rebuild_error(counts, rebuild(patterns, 24)) < 1e-12
    assert patterns_needed(patterns, 1.0) == 24


# --- Rules ------------------------------------------------------------


def test_maths_modules_avoid_banned_calls():
    banned = {"cov", "corrcoef", "gradient", "lstsq", "pinv"}
    for name in ("routing_data", "vectors", "matrix", "pca", "balance"):
        text = (ROOT / "src" / f"{name}.py").read_text("utf-8")
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Attribute):
                assert node.attr not in banned, name
            if isinstance(node, ast.Import):
                roots = {a.name.split(".")[0] for a in node.names}
                assert not roots & {"scipy", "sklearn"}, name
            if isinstance(node, ast.ImportFrom):
                root = (node.module or "").split(".")[0]
                assert root not in {"scipy", "sklearn"}, name


def test_top_agents_tie_by_id(source):
    rows, agents = source
    fleet = build_fleet(rows, agents)
    a = best_agent_for(fleet, "map ports", 1)

    twin_agent = {
        **next(agent for agent in agents if agent["id"] == a),
        "id": 999,
    }

    twin_rows = [{**row, "agent_id": 999} for row in rows if row["agent_id"] == a]

    twin_fleet = build_fleet(
        rows + twin_rows,
        agents + [twin_agent],
    )

    result = top_agents_for(twin_fleet, "map ports", 1, 2)

    assert [agent_id for agent_id, _ in result] == [a, 999]
    assert result[0][1] == result[1][1]
