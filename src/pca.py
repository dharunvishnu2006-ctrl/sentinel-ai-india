"""The fleet map: seven agent features drawn in 2D (v2 B6).

Steps: centre, covariance, eigh, sort, project. centre=False skips
the first step on purpose, to show why it matters.
"""

from dataclasses import dataclass

import numpy as np

from src.routing_data import Fleet


@dataclass(frozen=True)
class PCA:
    mean: np.ndarray  # (features,)
    axes: np.ndarray  # (features, features), one per column
    ratio: np.ndarray  # (features,), largest first


def unit_features(fleet: Fleet) -> np.ndarray:
    # Divide by training std only.
    # (agents, 7) / (7,) -> (agents, 7); centring comes later.
    return fleet.raw / fleet.scaler.std


def covariance(centred: np.ndarray) -> np.ndarray:
    # (features, agents) @ (agents, features) -> (features, features)
    return centred.T @ centred / (len(centred) - 1)


def fit_pca(values: np.ndarray, centre: bool = True) -> PCA:
    if len(values) < 2:
        raise ValueError("PCA needs at least two rows")
    mean = values.mean(axis=0)
    if not centre:
        mean = np.zeros_like(mean)
    variances, axes = np.linalg.eigh(covariance(values - mean))
    # Reverse: eigh sorts smallest first.
    order = np.argsort(variances)[::-1]
    variances, axes = variances[order], axes[:, order]
    if variances.sum() <= 0:
        raise ValueError("every row is the same")
    # Fix signs: largest weight positive.
    peak = np.abs(axes).argmax(axis=0)
    signs = np.sign(axes[peak, np.arange(axes.shape[1])])
    return PCA(mean, axes * signs, variances / variances.sum())


def project(values: np.ndarray, pca: PCA, k: int = 2) -> np.ndarray:
    # (agents, features) @ (features, k) -> (agents, k)
    return (values - pca.mean) @ pca.axes[:, :k]


def distances(points: np.ndarray) -> np.ndarray:
    # Reduce (agents, k) to (agents,).
    gaps = points - points.mean(axis=0)
    return np.sqrt((gaps**2).sum(axis=1))


def most_distant(fleet: Fleet, points: np.ndarray) -> tuple[int, float]:
    # Name the agent furthest out.
    far = distances(points)
    row = int(far.argmax())
    return fleet.agent_ids[row], float(far[row])
