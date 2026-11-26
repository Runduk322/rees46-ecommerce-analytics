import numpy as np
import pytest

from src.metrics import capture_at_k, lift_at_k


def test_capture_perfect_ranking():
    y = np.array([1, 1, 0, 0, 0, 0, 0, 0, 0, 0]); s = np.arange(10)[::-1]
    assert capture_at_k(y, s, 0.2) == 1.0 and lift_at_k(y, s, 0.2) == 5.0


def test_capture_random_is_k():
    rng = np.random.default_rng(0); y = rng.integers(0, 2, 100_000); s = rng.random(100_000)
    assert abs(capture_at_k(y, s, 0.1) - 0.1) < 0.01


def test_worst_ranking_is_zero():
    y = np.array([1, 1, 0, 0, 0, 0, 0, 0, 0, 0]); s = np.arange(10)
    assert capture_at_k(y, s, 0.2) == 0.0


def test_ties_are_order_independent_and_fractional():
    # all scores equal: any k captures exactly k of the positives (expected value), regardless of row order
    y = np.array([1, 0, 0, 0, 0, 0, 0, 0, 0, 1]); s = np.zeros(10)
    assert capture_at_k(y, s, 0.5) == pytest.approx(0.5)
    assert capture_at_k(y[::-1], s, 0.5) == pytest.approx(0.5)


def test_ties_at_boundary_split_proportionally():
    # top group: 1 row (pos); tie group of 4 rows at score 1 with 2 positives; k=0.3 -> n_top=3 -> takes 2 of the 4 tied
    s = np.array([2, 1, 1, 1, 1, 0, 0, 0, 0, 0]); y = np.array([1, 1, 0, 1, 0, 0, 0, 0, 0, 0])
    assert capture_at_k(y, s, 0.3) == pytest.approx((1 + 2 * 0.5) / 3)


def test_non_integer_k_n_is_rounded_to_nearest_row():
    y = np.array([1] + [0] * 6); s = np.arange(7)[::-1]   # k*n = 0.7 -> 1 row; 1.4 -> 1 row
    assert capture_at_k(y, s, 0.1) == 1.0 and capture_at_k(y, s, 0.2) == 1.0


def test_no_positives_gives_nan_and_bad_k_raises():
    assert np.isnan(capture_at_k(np.zeros(5), np.arange(5), 0.2))
    for k in (0, -0.1, 1.5):
        with pytest.raises(ValueError):
            capture_at_k(np.ones(5), np.arange(5), k)
    with pytest.raises(ValueError):
        capture_at_k(np.ones(5), np.arange(4), 0.2)
