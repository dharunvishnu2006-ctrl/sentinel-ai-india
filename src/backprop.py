"""Backpropagation through one routing choice (v2 B7).

Forward:  features -> score -> softmax -> cross-entropy.
Backward: the same stages in reverse. Each one takes the gradient
from above and multiplies it by its own slope (the chain rule).
One task at a time; F is (agents, 4), target is the chosen row.
This proves the slopes. It trains nothing: that is S21.
"""

import numpy as np

# Name the slopes we can drop.
# Score cannot go: shapes would clash.
DROPS = ("loss", "softmax")


# --- Forward ----------------------------------------------------------


def score(w: np.ndarray, F: np.ndarray) -> np.ndarray:
    # (agents, 4) @ (4,) -> (agents,)
    return F @ w


def softmax(s: np.ndarray) -> np.ndarray:
    # Subtract the max to avoid overflow.
    powers = np.exp(s - s.max())
    return powers / powers.sum()


def cross_entropy(p: np.ndarray, target: int) -> float:
    # Punish a low target probability.
    return float(-np.log(p[target]))


def chain_loss(w: np.ndarray, F: np.ndarray, target: int) -> float:
    return cross_entropy(softmax(score(w, F)), target)


# --- Backward ---------------------------------------------------------


def back_loss(
    above: float,
    p: np.ndarray,
    target: int,
    drop: bool = False,
) -> np.ndarray:
    # Slope of -log(p) is -1/p.
    slope = np.zeros_like(p)
    slope[target] = -1.0 if drop else -1.0 / p[target]
    # number * (agents,) -> (agents,)
    return above * slope


def back_softmax(
    above: np.ndarray,
    p: np.ndarray,
    drop: bool = False,
) -> np.ndarray:
    if drop:
        return above
    # Raising one score lowers the others:
    # (agents, agents) - (agents, agents)
    slope = np.diag(p) - np.outer(p, p)
    # (agents, agents) @ (agents,) -> (agents,)
    return slope.T @ above


def back_score(above: np.ndarray, F: np.ndarray) -> np.ndarray:
    # (4, agents) @ (agents,) -> (4,)
    return F.T @ above


def chain_gradient(
    w: np.ndarray,
    F: np.ndarray,
    target: int,
    drop_factor: str | None = None,
) -> np.ndarray:
    # drop_factor breaks one slope on purpose.
    if drop_factor is not None and drop_factor not in DROPS:
        raise ValueError(f"drop_factor must be one of {DROPS}")
    p = softmax(score(w, F))
    # Start at one: loss against itself.
    from_loss = back_loss(1.0, p, target, drop_factor == "loss")
    from_softmax = back_softmax(from_loss, p, drop_factor == "softmax")
    return back_score(from_softmax, F)
