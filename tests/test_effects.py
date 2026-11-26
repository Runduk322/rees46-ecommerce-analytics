import numpy as np
import pandas as pd

from src.effects import counterfactual_uplift, did_estimate


def synth_daily(base=100, spike_dates=(), spike=50, noise=0.5, seed=0):
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2019-10-01", "2019-11-30")
    y = base + rng.normal(0, noise, len(dates))
    df = pd.DataFrame({"date": dates, "y": y})
    df.loc[df["date"].isin(pd.to_datetime(list(spike_dates))), "y"] += spike
    return df


def synth_did(effect=5.0, seed=1, n_groups=60, days=10):
    rng = np.random.default_rng(seed)
    rows = []
    for g in range(n_groups):
        treated = int(g % 2 == 0)
        level = rng.normal(20, 3)
        for post in (0, 1):
            for _ in range(days):
                rows.append((g, post, treated, level + 2 * treated + 1.0 * post
                             + effect * treated * post + rng.normal(0, 1)))
    return pd.DataFrame(rows, columns=["group", "post", "treated", "y"])


def test_counterfactual_uplift_detects_spike():
    daily = synth_daily(base=100, spike_dates=["2019-11-29"], spike=50)
    r = counterfactual_uplift(daily, "2019-11-29", "2019-11-29", "2019-11-21")
    assert 40 < r["uplift"] < 60
    assert set(r) >= {"actual", "predicted", "uplift", "uplift_pct", "uplift_se"}
    assert abs(r["actual"] - r["predicted"] - r["uplift"]) < 1e-9


def test_counterfactual_window_sums_days():
    daily = synth_daily(base=100, spike_dates=["2019-11-29", "2019-11-30"], spike=50)
    r = counterfactual_uplift(daily, "2019-11-29", "2019-11-30", "2019-11-21")
    assert 80 < r["uplift"] < 120


def test_counterfactual_exclude_dates_cleans_training():
    daily = synth_daily(base=100, spike_dates=["2019-11-16", "2019-11-17", "2019-11-29"], spike=300)
    dirty = counterfactual_uplift(daily, "2019-11-29", "2019-11-29", "2019-11-21")
    clean = counterfactual_uplift(daily, "2019-11-29", "2019-11-29", "2019-11-21",
                                  exclude=["2019-11-16", "2019-11-17"])
    assert abs(clean["uplift"] - 300) < abs(dirty["uplift"] - 300)
    assert 280 < clean["uplift"] < 320


def test_counterfactual_no_effect_is_near_zero():
    daily = synth_daily(base=100)
    r = counterfactual_uplift(daily, "2019-11-22", "2019-11-28", "2019-11-21")
    assert abs(r["uplift"]) < 4 * r["uplift_se"]


def test_did_known_effect():
    r = did_estimate(synth_did(effect=5.0, seed=1))
    assert abs(r["effect"] - 5.0) < 0.5 and r["se"] > 0


def test_did_zero_effect_not_significant():
    r = did_estimate(synth_did(effect=0.0, seed=5))
    assert abs(r["effect"]) < 3 * r["se"]
