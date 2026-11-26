import numpy as np
import pandas as pd

from src.metrics import lift_at_k
from src.train import ALL_FEATURES, evaluate, fit_lgbm, fit_logreg


def _synthetic(n, rng):
    X = pd.DataFrame(rng.gamma(2.0, 2.0, size=(n, len(ALL_FEATURES))), columns=ALL_FEATURES)
    X.loc[rng.random(n) < 0.3, "avg_viewed_price_14d"] = np.nan
    logit = -3 + 0.6 * X["carts_3d"] - 0.3 * X["recency_days"]
    y = (rng.random(n) < 1 / (1 + np.exp(-logit))).astype(int)
    return X, y


def test_models_learn_real_signal():
    rng = np.random.default_rng(0)
    (Xa, ya), (Xv, yv), (Xt, yt) = (_synthetic(20_000, rng) for _ in range(3))
    lg = fit_lgbm(Xa, ya, Xv, yv, n_estimators=100, n_jobs=2)
    assert evaluate(yt, lg.predict_proba(Xt[ALL_FEATURES])[:, 1])["lift_at_10"] > 2
    base = fit_logreg(Xa, ya)
    assert evaluate(yt, base.predict_proba(Xt[["recency_days", "frequency_purchases", "monetary"]])[:, 1])["roc_auc"] > 0.55


def test_shuffled_labels_give_random_lift():
    """Leakage guard: with labels shuffled the same pipeline must rank no better than random (lift ~ 1)."""
    rng = np.random.default_rng(1)
    (Xa, ya), (Xv, yv), (Xt, yt) = (_synthetic(30_000, rng) for _ in range(3))
    ya, yv = rng.permutation(ya), rng.permutation(yv)
    lg = fit_lgbm(Xa, ya, Xv, yv, n_estimators=100, n_jobs=2)
    lift = lift_at_k(yt, lg.predict_proba(Xt[ALL_FEATURES])[:, 1], 0.1)
    assert 0.8 < lift < 1.25
