"""Purchase-propensity models: logistic regression baseline vs LightGBM, evaluated on a later week."""
import json
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer, StandardScaler

from src.features import build_dataset
from src.metrics import capture_at_k, lift_at_k

SEED = 42
MODELS_DIR = Path(__file__).resolve().parent.parent / "models"
LOGREG_FEATURES = ["recency_days", "frequency_purchases", "monetary"]
ALL_FEATURES = [
    "recency_days", "frequency_purchases", "monetary",
    "views_1d", "views_3d", "views_7d", "views_14d",
    "carts_1d", "carts_3d", "carts_7d", "carts_14d",
    "abandoned_carts_7d", "n_categories_14d", "avg_viewed_price_14d", "sessions_7d",
]
# Cutoffs (see docs/decisions.md): each target window ends <= next cutoff; valid window avoids the 15-17.11 anomaly.
DEFAULT_TRAIN = ["2019-10-15", "2019-10-22", "2019-10-29"]
DEFAULT_VALID = "2019-11-05"
DEFAULT_TEST = "2019-11-22"
DEFAULT_EXTRA = ["2019-11-23"]


def _log_counts(X):
    """log1p on heavy-tailed RFM columns (frequency, monetary); recency (bounded, days) stays linear."""
    X = np.asarray(X, dtype=float).copy()
    X[:, 1:] = np.log1p(X[:, 1:])
    return X


def fit_logreg(X, y) -> Pipeline:
    """Baseline: log1p(frequency, monetary) -> StandardScaler -> LogisticRegression on LOGREG_FEATURES."""
    pipe = Pipeline([
        ("log", FunctionTransformer(_log_counts)),
        ("scale", StandardScaler()),
        ("lr", LogisticRegression(max_iter=300, random_state=SEED)),
    ])
    return pipe.fit(X[LOGREG_FEATURES], y)


def fit_lgbm(X, y, X_valid, y_valid, early_stopping_rounds: int | None = 50, **overrides) -> lgb.LGBMClassifier:
    """LightGBM on all features. NaN (avg_viewed_price_14d with no views) is handled natively.

    Early stopping on valid average precision (PR-AUC: the metric that matches the rare-positive
    ranking task; logloss would reward calibration instead). Test data is never passed here.
    """
    params = dict(
        objective="binary", n_estimators=1000, learning_rate=0.05, num_leaves=63, min_child_samples=200,
        subsample=0.8, subsample_freq=1, colsample_bytree=0.8, reg_lambda=1.0,
        random_state=SEED, n_jobs=8, verbose=-1,
    )
    params.update(overrides)
    model = lgb.LGBMClassifier(**params)
    model.fit(
        X[ALL_FEATURES], y, eval_set=[(X_valid[ALL_FEATURES], y_valid)], eval_metric="average_precision",
        callbacks=[lgb.early_stopping(early_stopping_rounds, first_metric_only=True, verbose=False)] if early_stopping_rounds else [],
    )
    return model


def evaluate(y, scores) -> dict:
    y = np.asarray(y)
    return {
        "pr_auc": float(average_precision_score(y, scores)),
        "roc_auc": float(roc_auc_score(y, scores)),
        "capture_at_10": capture_at_k(y, scores, 0.10),
        "capture_at_20": capture_at_k(y, scores, 0.20),
        "lift_at_10": lift_at_k(y, scores, 0.10),
    }


def _load(client, cutoff):
    df = build_dataset(client, cutoff)
    df[ALL_FEATURES] = df[ALL_FEATURES].astype("float32")
    return df


def run(train_cutoffs: list[str] = DEFAULT_TRAIN, valid_cutoff: str = DEFAULT_VALID,
        test_cutoff: str = DEFAULT_TEST, extra_cutoffs: list[str] = DEFAULT_EXTRA,
        models_dir: Path = MODELS_DIR, client=None, shap_sample: int = 50_000) -> dict:
    """Train logreg + lgbm, evaluate on test (and extra cutoffs), save artefacts to `models_dir`.

    Returns {"logreg": {...}, "lgbm": {...}, "test_pos_rate": float, "extra": {cutoff: {...}},
    "best_iteration": int}. Test (and extra) are used only for the final metrics.
    """
    import joblib
    import shap
    from src.db import get_client

    client = client or get_client(send_receive_timeout=1800)
    models_dir = Path(models_dir); models_dir.mkdir(parents=True, exist_ok=True)
    tr = pd.concat([_load(client, c) for c in train_cutoffs], ignore_index=True)
    va = _load(client, valid_cutoff)
    logreg = fit_logreg(tr, tr["target"])
    lgbm = fit_lgbm(tr, tr["target"], va, va["target"])

    def score(df):
        return {"logreg": logreg.predict_proba(df[LOGREG_FEATURES])[:, 1],
                "lgbm": lgbm.predict_proba(df[ALL_FEATURES])[:, 1]}

    def eval_cutoff(cutoff):
        df = _load(client, cutoff); sc = score(df)
        pd.DataFrame({"user_id": df["user_id"], "target": df["target"], **{f"p_{k}": v for k, v in sc.items()}}) \
            .to_parquet(models_dir / f"preds_{cutoff}.parquet")
        return df, {m: evaluate(df["target"], v) for m, v in sc.items()}, float(df["target"].mean())

    te, test_metrics, pos_rate = eval_cutoff(test_cutoff)
    extra = {}
    for c in extra_cutoffs:
        _, m, pr = eval_cutoff(c); m["pos_rate"] = pr; extra[c] = m

    lgbm.booster_.save_model(str(models_dir / "lgbm.txt"))
    joblib.dump(logreg, models_dir / "logreg.joblib")
    sample = te.sample(min(shap_sample, len(te)), random_state=SEED)[ALL_FEATURES]
    sv = shap.TreeExplainer(lgbm.booster_).shap_values(sample)
    sv = sv[1] if isinstance(sv, list) else sv
    np.save(models_dir / "shap_values.npy", sv)
    sample.to_parquet(models_dir / "shap_sample.parquet")

    result = {"logreg": test_metrics["logreg"], "lgbm": test_metrics["lgbm"], "test_pos_rate": pos_rate,
              "extra": extra, "best_iteration": int(lgbm.best_iteration_),
              "cutoffs": {"train": list(train_cutoffs), "valid": valid_cutoff, "test": test_cutoff}}
    (models_dir / "metrics.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


if __name__ == "__main__":
    res = run()
    table = pd.DataFrame({m: res[m] for m in ("logreg", "lgbm")}).T
    print(table.round(4).to_string())
    print(f"test positive rate (PR-AUC of a random model): {res['test_pos_rate']:.4f}")
    for c, m in res["extra"].items():
        print(c, "pos_rate", round(m["pos_rate"], 4), {k: {a: round(b, 4) for a, b in v.items()} for k, v in m.items() if isinstance(v, dict)})
