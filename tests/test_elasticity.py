import numpy as np
import pandas as pd
import statsmodels.formula.api as smf

from src.elasticity import estimate_elasticity


def synth_panel(elasticity=-1.5, n_products=50, days=30, seed=0, zero_share=0.0, noise=0.1):
    """log q = a_i + dow_effect + elasticity * log p + noise; prices vary around a product level."""
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2019-10-01", periods=days)
    rows = []
    for pid in range(n_products):
        a = rng.normal(2.0, 1.0)
        base = rng.uniform(10, 500)
        for d in dates:
            price = base * np.exp(rng.normal(0, 0.2))
            lq = a + 0.1 * d.day_of_week + elasticity * np.log(price) + rng.normal(0, noise)
            rows.append((pid, d, price, np.exp(lq)))
    df = pd.DataFrame(rows, columns=["product_id", "date", "price", "qty"])
    if zero_share:
        df.loc[rng.random(len(df)) < zero_share, "qty"] = 0
    return df


def test_elasticity_recovers_known_value():
    df = synth_panel(elasticity=-1.5, n_products=50, days=30, seed=0)
    r = estimate_elasticity(df)
    assert abs(r["elasticity"] + 1.5) < 0.1
    assert r["n_products"] == 50 and r["n_obs"] == 50 * 30 and r["se"] > 0


def test_elasticity_ignores_zero_qty_days():
    df = synth_panel(elasticity=-1.5, n_products=50, days=30, seed=0, zero_share=0.3)
    r = estimate_elasticity(df)
    assert np.isfinite(r["elasticity"])
    assert r["n_obs"] == (df["qty"] > 0).sum()


def test_elasticity_drops_constant_price_products():
    df = synth_panel(n_products=10, days=20, seed=2)
    const = df[df["product_id"] == 0].copy()
    const["product_id"] = 999
    const["price"] = 100.0
    r = estimate_elasticity(pd.concat([df, const]))
    assert r["n_products"] == 10


def test_within_transform_equals_dummy_regression():
    """Same coefficient as C(product_id); SE differs only by the dof factor (nested FE not counted)."""
    df = synth_panel(n_products=12, days=15, seed=3)
    r = estimate_elasticity(df)
    d = df.assign(ly=np.log(df["qty"]), lp=np.log(df["price"]), dow=df["date"].dt.day_of_week)
    m = smf.ols("ly ~ lp + C(product_id) + C(dow)", d).fit(
        cov_type="cluster", cov_kwds={"groups": d["product_id"]})
    assert abs(r["elasticity"] - m.params["lp"]) < 1e-8
    n = len(d)
    k_dummy = m.df_model + 1          # incl. constant and 11 product dummies
    k_within = 1 + 6                   # lp + 6 dow dummies
    expected_se = m.bse["lp"] * np.sqrt((n - k_dummy) / (n - k_within))
    assert abs(r["se"] - expected_se) < 1e-8


def test_date_effects_absorb_common_shocks():
    df = synth_panel(elasticity=-1.0, n_products=60, days=30, seed=4)
    shock = df["date"].map(lambda d: 0.8 if d.day in (10, 11) else 0.0)
    df["qty"] = df["qty"] * np.exp(shock)
    df["price"] = df["price"] * np.exp(-0.5 * shock)     # sale days: price down, demand up for everyone
    biased = estimate_elasticity(df)["elasticity"]
    fixed = estimate_elasticity(df, time_effects="date")["elasticity"]
    assert abs(fixed + 1.0) < 0.1 < abs(biased + 1.0)
