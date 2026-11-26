"""Quasi-experimental effects: counterfactual (forecast) uplift and difference-in-differences."""
import numpy as np
import pandas as pd
import statsmodels.api as sm


def _design(dates: pd.Series, t0: pd.Timestamp, dows: list[int]) -> pd.DataFrame:
    X = pd.DataFrame({"const": 1.0, "trend": (dates - t0).dt.days.astype(float)}, index=dates.index)
    for k in dows[1:]:
        X[f"dow{k}"] = (dates.dt.day_of_week == k).astype(float)
    return X


def counterfactual_uplift(daily: pd.DataFrame, event_start: str, event_end: str, train_end: str,
                          exclude=()) -> dict:
    """Counterfactual for the event window: OLS `y ~ trend + C(dow)` fitted on dates <= train_end
    (minus `exclude` dates, e.g. earlier spikes or data gaps), forecast on [event_start, event_end].

    daily: columns date, y. Returns window sums: actual, predicted, uplift = actual - predicted, uplift_pct
    (of predicted) and uplift_se (std. error of the forecast error of the sum: parameter uncertainty plus
    residual noise; assumes independent residuals, so it is optimistic for autocorrelated series).
    A negative uplift in a window right after an event is read as pull-forward of demand.
    """
    d = daily.assign(date=pd.to_datetime(daily["date"])).sort_values("date").reset_index(drop=True)
    excl = pd.to_datetime(list(exclude))
    train = d[(d["date"] <= pd.Timestamp(train_end)) & ~d["date"].isin(excl)]
    ev = d[(d["date"] >= pd.Timestamp(event_start)) & (d["date"] <= pd.Timestamp(event_end))]
    if len(ev) == 0 or len(train) < 14:
        raise ValueError("empty event window or too short training period")
    dows = sorted(train["date"].dt.day_of_week.unique())
    t0 = train["date"].min()
    Xtr = _design(train["date"], t0, dows)
    res = sm.OLS(train["y"].astype(float), Xtr).fit()
    Xev = _design(ev["date"], t0, dows).reindex(columns=Xtr.columns, fill_value=0.0)
    pred = float(np.asarray(Xev @ res.params).sum())
    s = Xev.sum().to_numpy()
    se = float(np.sqrt(s @ res.cov_params().to_numpy() @ s + len(ev) * res.scale))
    actual = float(ev["y"].sum())
    return {"actual": actual, "predicted": pred, "uplift": actual - pred,
            "uplift_pct": (actual - pred) / pred if pred else float("nan"), "uplift_se": se}


def did_estimate(df: pd.DataFrame) -> dict:
    """OLS `y ~ treated * post`; the effect is the interaction coefficient, SE clustered by `group`.

    df: columns group (unit, e.g. category), post (0/1), treated (0/1), y. A quasi-experiment: the effect is
    causal only under parallel trends, which is checked separately (pre-period trends), not assumed here.
    """
    X = pd.DataFrame({"const": 1.0, "treated": df["treated"].astype(float), "post": df["post"].astype(float)})
    X["treated:post"] = X["treated"] * X["post"]
    res = sm.OLS(df["y"].astype(float), X).fit(
        cov_type="cluster", cov_kwds={"groups": pd.factorize(df["group"])[0]})
    return {"effect": float(res.params["treated:post"]), "se": float(res.bse["treated:post"]),
            "n_groups": int(df["group"].nunique()), "n_obs": int(len(df))}
