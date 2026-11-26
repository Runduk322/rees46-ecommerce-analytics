"""Ranking metrics for propensity models."""
import numpy as np


def capture_at_k(y_true, scores, k: float) -> float:
    """Share of all positives that fall into the top-`k` fraction of rows by score.

    Rounding: the top group has n_top = clip(round(k * n), 1, n) rows (nearest row; Python/NumPy
    round-half-even). Ties: rows tied at the boundary score are taken fractionally (a share of their
    positives equal to the share of the tie group that fits), so the result does not depend on row order.
    Returns NaN when there are no positives. `k` must be in (0, 1].
    """
    y = np.asarray(y_true, dtype=float); s = np.asarray(scores, dtype=float)
    if y.shape != s.shape or y.ndim != 1:
        raise ValueError("y_true and scores must be 1-D arrays of the same length")
    if not 0 < k <= 1:
        raise ValueError(f"k must be in (0, 1], got {k!r}")
    n = len(y); total = y.sum()
    if total == 0:
        return float("nan")
    n_top = min(max(int(round(k * n)), 1), n)
    order = np.argsort(-s, kind="stable")
    ys, ss = y[order], s[order]
    t = ss[n_top - 1]
    n_gt = int(np.searchsorted(-ss, -t, side="left"))        # rows strictly above the boundary score
    n_ge = int(np.searchsorted(-ss, -t, side="right"))       # rows >= boundary score
    pos_gt = ys[:n_gt].sum()
    pos_tie = ys[n_gt:n_ge].sum()
    frac = (n_top - n_gt) / (n_ge - n_gt)
    return float((pos_gt + pos_tie * frac) / total)


def lift_at_k(y_true, scores, k: float) -> float:
    """capture_at_k / k: how many times better than random contact of the same share."""
    return capture_at_k(y_true, scores, k) / k
