"""B7 tests: routing rows and slopes checked numerically."""

import ast

import numpy as np
import pytest

from src.backprop import (
    DROPS,
    back_loss,
    back_score,
    back_softmax,
    chain_gradient,
    chain_loss,
    cross_entropy,
    score,
    softmax,
)
from src.calculus import (
    largest_difference,
    load_score,
    load_score_slope,
    numeric_derivative,
    numeric_gradient,
    routing_cost,
    routing_gradient,
    useful,
    useful_slope,
)
from src.db import ROOT
from src.fleet_seed import SEED, TASK_NAMES
from src.routing_data import (
    build_fleet,
    candidate_rows,
    example_tasks,
    held_out_rows,
    met_sla,
    read_rows,
    split_tables,
    training_rows,
)

NOW = "2026-12-14 00:00:00"
CUTOFF = "2026-12-07 00:00:00"
TOLERANCE = 1e-6


@pytest.fixture(scope="module")
def rows(fleet_db):
    return read_rows(fleet_db)[0]


@pytest.fixture(scope="module")
def tables(rows):
    return split_tables(rows)


@pytest.fixture(scope="module")
def weights():
    # Stay away from the minimum.
    return np.random.default_rng(SEED).normal(size=5)


# --- Rows and labels --------------------------------------------------


def _task(lead_s, created="2026-12-13 12:00:00", status="done"):
    return {"lead_s": lead_s, "created_at": created, "status": status}


def test_sla_label_uses_lead_time_only():
    assert met_sla(_task(299), NOW) == 1
    assert met_sla(_task(300), NOW) == 0
    assert met_sla(_task(20, status="failed"), NOW) == 1


def test_unfinished_task_is_missed_once_too_old():
    assert met_sla(_task(None, "2026-12-13 23:55:00"), NOW) == 0
    assert met_sla(_task(None, "2026-12-13 23:55:01"), NOW) is None


def test_undecided_tasks_are_left_out(rows, tables):
    young = {
        **rows[-1],
        "created_at": "2026-12-13 23:59:00",
        "started_at": None,
        "finished_at": None,
        "lead_s": None,
    }
    other = split_tables([*rows, young])
    assert len(other.held_y) == len(tables.held_y)


def test_rows_have_ones_then_scaled_columns(fleet_db, tables):
    x, y = training_rows(fleet_db)
    held_x, held_y = held_out_rows(fleet_db)
    assert x.shape == (len(y), 5) and held_x.shape == (len(held_y), 5)
    assert (x[:, 0] == 1).all() and (held_x[:, 0] == 1).all()
    assert np.allclose(x[:, 1:].mean(axis=0), 0)
    assert np.allclose(x[:, 1:].std(axis=0), 1)
    assert set(y) == set(held_y) == {0.0, 1.0}
    assert np.array_equal(x, tables.train_x)
    assert np.array_equal(held_x, tables.held_x)


def test_split_covers_every_seeded_task(rows, tables):
    before = sum(r["created_at"] < CUTOFF for r in rows)
    assert len(tables.train_y) == before
    assert len(tables.held_y) == len(rows) - before


def test_held_out_week_not_in_training(rows, tables):
    poisoned = []
    for row in rows:
        if row["created_at"] >= CUTOFF:
            row = {**row, "load": 1e6, "avg_ms": 1e9, "lead_s": 1e6}
        poisoned.append(row)
    other = split_tables(poisoned)
    assert np.array_equal(other.train_x, tables.train_x)
    assert np.array_equal(other.train_y, tables.train_y)
    assert np.array_equal(other.scaler.mean, tables.scaler.mean)
    assert np.array_equal(other.scaler.std, tables.scaler.std)
    # Prove the poison would show.
    assert not np.allclose(other.held_x, tables.held_x)
    everything = split_tables(poisoned, "2026-12-21 00:00:00")
    assert not np.allclose(everything.scaler.mean, tables.scaler.mean)


# --- Numeric slopes ---------------------------------------------------


def test_numeric_derivative_on_known_curve():
    assert numeric_derivative(lambda x: x**3, 2.0) == pytest.approx(12)
    assert numeric_derivative(np.sin, 0.0) == pytest.approx(1)


def test_numeric_gradient_keeps_weights():
    w = np.array([1, 2, 3])
    slopes = numeric_gradient(lambda v: float((v**2).sum()), w)
    assert slopes == pytest.approx(np.array([2, 4, 6]))
    assert w.tolist() == [1, 2, 3]


def test_largest_difference_refuses_other_shapes():
    assert largest_difference(np.ones(3), np.array([1, 1, 3])) == 2
    with pytest.raises(ValueError):
        largest_difference(np.ones(3), np.ones((3, 1)))


@pytest.mark.parametrize("load", [0.0, 0.1, 0.3, 0.5, 0.9])
def test_product_and_quotient_rules_match_numeric(load):
    product = numeric_derivative(useful, load)
    assert useful_slope(load) == pytest.approx(product, abs=TOLERANCE)
    quotient = numeric_derivative(load_score, load)
    assert load_score_slope(load) == pytest.approx(quotient, abs=TOLERANCE)


# --- Routing cost -----------------------------------------------------


def test_routing_cost_by_hand():
    x = np.array([[1.0, 2.0], [1.0, 0.0]])
    w, y = np.array([1.0, 1.0]), np.array([1.0, 0.0])
    # Misses are 2 and 1.
    assert routing_cost(w, x, y) == 2.5
    assert routing_gradient(w, x, y).tolist() == [3.0, 4.0]


def _numeric(tables, w):
    x, y = tables.train_x, tables.train_y
    return numeric_gradient(lambda v: routing_cost(v, x, y), w)


def test_gradient_matches_numeric(tables, weights):
    ours = routing_gradient(weights, tables.train_x, tables.train_y)
    numeric = _numeric(tables, weights)
    assert largest_difference(ours, numeric) < TOLERANCE


def test_dropped_factor_is_caught(tables, weights):
    x, y = tables.train_x, tables.train_y
    wrong = routing_gradient(weights, x, y, drop_factor=True)
    assert largest_difference(wrong, _numeric(tables, weights)) > 0.01


# --- Softmax chain ----------------------------------------------------


@pytest.fixture(scope="module")
def fleet(fleet_db):
    return build_fleet(*read_rows(fleet_db))


@pytest.fixture(scope="module")
def examples(fleet, tables):
    tasks = example_tasks(fleet)
    return [candidate_rows(fleet, t, tables.scaler) for t in tasks]


def _chain_numeric(w, table, target):
    return numeric_gradient(lambda v: chain_loss(v, table, target), w)


def test_one_example_per_task_name(fleet):
    names = [t["name"] for t in example_tasks(fleet)]
    seeded = {name for group in TASK_NAMES.values() for name in group}
    assert len(names) == len(set(names)) and set(names) == seeded


def test_candidates_are_one_kind_with_target(fleet, tables):
    for task in example_tasks(fleet):
        kind = fleet.kinds[task["agent_id"]]
        ids = [i for i in fleet.agent_ids if fleet.kinds[i] == kind]
        table, target = candidate_rows(fleet, task, tables.scaler)
        assert table.shape == (len(ids), 4)
        assert ids[target] == task["agent_id"]
        # Undo the scaling, compare means.
        raw = tables.scaler.inverse(table)
        row = fleet.agent_ids.index(task["agent_id"])
        assert np.allclose(raw[target, :3], fleet.raw[row, :3])
        assert set(raw[:, 3].round(9)) <= {0.0, 1.0}


def test_softmax_sums_to_one_and_survives_large_scores():
    p = softmax(np.array([1000.0, 1000.0, 0.0]))
    assert p == pytest.approx([0.5, 0.5, 0])
    assert softmax(np.array([1.0, 2.0, 3.0])).sum() == pytest.approx(1)


def test_each_backward_stage_matches_numeric(weights):
    rng = np.random.default_rng(SEED)
    w, table, up = weights[:4], rng.normal(size=(6, 4)), rng.normal(size=6)
    s = score(w, table)
    p = softmax(s)
    numeric = numeric_gradient(lambda v: float(up @ score(v, table)), w)
    assert largest_difference(back_score(up, table), numeric) < TOLERANCE
    numeric = numeric_gradient(lambda v: float(up @ softmax(v)), s)
    assert largest_difference(back_softmax(up, p), numeric) < TOLERANCE
    # Near zero, -log(p) bends too sharply.
    p = np.array([0.2, 0.3, 0.5])
    numeric = numeric_gradient(lambda v: 3 * cross_entropy(v, 2), p)
    assert largest_difference(back_loss(3.0, p, 2), numeric) < TOLERANCE


def test_backprop_chain_matches_numeric(examples, weights):
    w = weights[:4]
    for table, target in examples:
        ours = chain_gradient(w, table, target)
        numeric = _chain_numeric(w, table, target)
        assert largest_difference(ours, numeric) < TOLERANCE


@pytest.mark.parametrize("drop", DROPS)
def test_dropped_chain_factor_is_caught(examples, weights, drop):
    w = weights[:4]
    for table, target in examples:
        wrong = chain_gradient(w, table, target, drop_factor=drop)
        numeric = _chain_numeric(w, table, target)
        assert largest_difference(wrong, numeric) > 0.01


def test_unknown_drop_factor_is_refused(examples, weights):
    table, target = examples[0]
    with pytest.raises(ValueError):
        chain_gradient(weights[:4], table, target, drop_factor="score")


# --- Rules ------------------------------------------------------------


@pytest.mark.parametrize("name", ["calculus", "backprop"])
def test_b7_modules_avoid_banned_calls(name):
    banned = {"cov", "corrcoef", "gradient", "lstsq", "pinv"}
    text = (ROOT / "src" / f"{name}.py").read_text("utf-8")
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Attribute):
            assert node.attr not in banned
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            line = ast.unparse(node)
            assert "scipy" not in line and "sklearn" not in line


def test_routing_gradient_by_hand_at_zero():
    X = np.array([[1, 2, 1], [1, 1, 2], [1, 3, 1]])
    y = np.array([1, 0, 1])
    w = np.zeros(3)
    expected = np.array([-4 / 3, -10 / 3, -4 / 3])
    assert np.allclose(routing_gradient(w, X, y), expected)
