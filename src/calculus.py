"""Slopes, each one checked against a numeric estimate (v2 B7).

A slope says how much the answer moves when one input moves a
little. Every formula here has a numeric twin to compare with.
No training loop: S21 imports routing_cost and routing_gradient.
"""

from typing import Callable

import numpy as np

STEP = 1e-5
# Set by hand, not fitted.
DELAY = 2.0


# --- Numeric slopes ---------------------------------------------------


def numeric_derivative(
    f: Callable[[float], float],
    x: float,
    h: float = STEP,
) -> float:
    # Step both ways, divide by 2h.
    return (f(x + h) - f(x - h)) / (2 * h)


def numeric_gradient(
    f: Callable[[np.ndarray], float],
    w: np.ndarray,
) -> np.ndarray:
    # Move one weight at a time.
    base = np.array(w, dtype=float)
    slopes = np.zeros_like(base)
    for i in range(base.size):

        def along(value: float, i: int = i) -> float:
            # Change weight i in a copy.
            moved = base.copy()
            moved.flat[i] = value
            return f(moved)

        slopes.flat[i] = numeric_derivative(along, float(base.flat[i]))
    return slopes


def largest_difference(a: np.ndarray, b: np.ndarray) -> float:
    # Refuse shapes that would broadcast.
    if np.shape(a) != np.shape(b):
        raise ValueError(f"shapes differ: {np.shape(a)}, {np.shape(b)}")
    return float(np.abs(np.asarray(a) - np.asarray(b)).max())


# --- Product and quotient rules ---------------------------------------


def useful(load: float) -> float:
    # Multiply load by room left.
    return load * (1 - load)


def useful_slope(load: float) -> float:
    # Product rule: u'v + uv'.
    u, u_slope = load, 1.0
    v, v_slope = 1 - load, -1.0
    return u_slope * v + u * v_slope


def load_score(load: float) -> float:
    # Divide useful work by delay.
    return useful(load) / (1 + DELAY * load)


def load_score_slope(load: float) -> float:
    # Quotient rule: (u'v - uv') / v^2.
    u, u_slope = useful(load), useful_slope(load)
    v, v_slope = 1 + DELAY * load, DELAY
    return (u_slope * v - u * v_slope) / v**2


# --- Routing cost -----------------------------------------------------


def routing_cost(w: np.ndarray, X: np.ndarray, y: np.ndarray) -> float:
    # (n, 5) @ (5,) - (n,) -> (n,)
    miss = X @ w - y
    return float((miss**2).mean())


def routing_gradient(
    w: np.ndarray,
    X: np.ndarray,
    y: np.ndarray,
    drop_factor: bool = False,
) -> np.ndarray:
    # The 2 comes from the square:
    # the slope of miss**2 is 2 * miss.
    # drop_factor leaves it out on purpose.
    factor = 1.0 if drop_factor else 2.0
    # (n, 5) @ (5,) - (n,) -> (n,)
    miss = X @ w - y
    # (5, n) @ (n,) -> (5,)
    return (factor / len(y)) * X.T @ miss
