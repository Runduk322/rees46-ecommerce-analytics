"""Price elasticity of demand: log-log panel regression with product fixed effects."""
import numpy as np
import pandas as pd
import statsmodels.api as sm


def estimate_elasticity(df: pd.DataFrame, time_effects: str = "dow", min_days: int = 2) -> dict:
    """OLS `log(qty) ~ log(price) + C(product_id) + C(dow)`, SE clustered by product_id.

    df: columns product_id, date, price, qty. Used: rows with qty > 0 and price > 0, products with more than
    one distinct price and at least `min_days` such rows. `time_effects`: "dow" (default, as in the plan) or
    "date" (a dummy per calendar day: absorbs shocks common to all products, e.g. sale days).

    Product fixed effects are absorbed by the within transformation (demean y, x and the time dummies by
    product) - identical coefficients to C(product_id) dummies (Frisch-Waugh-Lovell), but feasible with
    thousands of products. Degrees of freedom: the product effects are nested in the clusters, so (as in Stata
    `xtreg, fe vce(cluster)`) they are NOT counted in the small-sample factor (N-1)/(N-K): K = slope + time dummies.
    Returns elasticity, se, ci_low/ci_high (normal, 95%), n_products, n_obs.
    """
    if time_effects not in ("dow", "date"):
        raise ValueError("time_effects must be 'dow' or 'date'")
    d = df.loc[(df["qty"] > 0) & (df["price"] > 0), ["product_id", "date", "price", "qty"]].copy()
    g = d.groupby("product_id")
    d = d[(g["price"].transform("nunique") > 1) & (g["price"].transform("size") >= min_days)]
    if d["product_id"].nunique() < 2:
        raise ValueError("not enough products with price variation")
    d["date"] = pd.to_datetime(d["date"])
    d["y"] = np.log(d["qty"].astype(float))
    d["x"] = np.log(d["price"].astype(float))
    key = d["date"].dt.day_of_week if time_effects == "dow" else d["date"].dt.normalize()
    dummies = pd.get_dummies(key, prefix="t", drop_first=True, dtype=float)
    cols = pd.concat([d[["y", "x"]], dummies], axis=1)
    within = cols - cols.groupby(d["product_id"].to_numpy()).transform("mean")
    within = within.loc[:, (within.abs().max() > 1e-12) | within.columns.isin(["y", "x"])]
    X = within.drop(columns="y")
    res = sm.OLS(within["y"], X).fit(
        cov_type="cluster", cov_kwds={"groups": pd.factorize(d["product_id"])[0]})
    b, se = float(res.params["x"]), float(res.bse["x"])
    return {"elasticity": b, "se": se, "ci_low": b - 1.96 * se, "ci_high": b + 1.96 * se,
            "n_products": int(d["product_id"].nunique()), "n_obs": int(len(d))}
