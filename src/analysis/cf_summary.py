"""Summaries of the with/without-virtuals counterfactual, per derate mode.

Kept free of DuckDB so the API, the static export and the bundle-only sample check
can all share one definition of every reported number.

What the dollar figures are - and are not
-----------------------------------------
`delta_cost_usd = delta_price * iso_load` is the **day-ahead energy cost effect,
system price only**. It is not a procurement cost: it excludes real-time settlement,
uplift (bid cost recovery, RUC) and congestion, and commitment is frozen by
construction because the derate is held fixed.

The weight is always `iso_load`, the physical load CAISO scheduled. It is never the
engine's cleared quantity, which also contains virtual demand and exports and runs
roughly 40% above load.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

LOAD_COL = "iso_load"
COST_LABEL = "day-ahead energy cost effect, system price only"


def add_cost(df: pd.DataFrame) -> pd.DataFrame:
    """Attach the hourly dollar effect. One row is one hour, so MW x $/MWh = $."""
    df = df.copy()
    df["delta_cost_usd"] = df["delta_price"] * df[LOAD_COL]
    return df


def load_weighted_mean(delta_price: pd.Series, load: pd.Series) -> float:
    """sum(delta_price * load) / sum(load) over hours where both are known."""
    ok = delta_price.notna() & load.notna()
    den = float(load[ok].sum())
    return float((delta_price[ok] * load[ok]).sum() / den) if den > 0 else float("nan")


def _group(df: pd.DataFrame, key: str) -> list:
    out = []
    for k, g in df.groupby(key, sort=True):
        dp = g.delta_price
        out.append({
            key: int(k),
            "mean": float(dp.mean()), "std": float(dp.std()),
            "min": float(dp.min()), "max": float(dp.max()), "count": int(len(g)),
            "median": float(dp.median()),
            "share_positive": float((dp > 0).mean()),
            "load_weighted_mean": load_weighted_mean(dp, g[LOAD_COL]),
            "cost_usd": float(g.delta_cost_usd.sum(skipna=True)),
        })
    return out


def summarize_mode(df: pd.DataFrame) -> dict:
    """All reported statistics for one mode's hourly counterfactual rows.

    Expects `delta_price` and `iso_load`; rows with a NaN `delta_price` are hours
    skipped because no valid derate could be fitted, and are counted, not averaged.
    """
    skipped = int(df.delta_price.isna().sum())
    df = add_cost(df[df.delta_price.notna()])
    dp = df.delta_price
    have_load = df[LOAD_COL].notna()

    out = dict(
        overall=dict(
            # unweighted: every hour counts the same, 3 a.m. and 6 p.m. alike
            mean=float(dp.mean()), median=float(dp.median()), sd=float(dp.std()),
            mean_abs=float(dp.abs().mean()),
            pct_hours_moved=float((dp.abs() > 0.01).mean()),
            p05=float(dp.quantile(.05)), p95=float(dp.quantile(.95)),
            n=int(len(df)),
            share_positive=float((dp > 0).mean()),
            load_weighted_mean=load_weighted_mean(dp, df[LOAD_COL]),
            cost_usd=float(df.delta_cost_usd.sum(skipna=True)),
            load_mwh=float(df.loc[have_load, LOAD_COL].sum()),
            n_with_load=int(have_load.sum()),
            n_skipped=skipped,
        ),
        monthly=_group(df, "month") if "month" in df else [],
        by_hour=_group(df, "opr_hr") if "opr_hr" in df else [],
    )

    if {"virt_supply_itm", "virt_demand_itm"} <= set(df.columns):
        raw = df.virt_supply_itm - df.virt_demand_itm
        out["net_virtual"] = dict(
            # MW priced at or beyond the realised *system* price - an approximation
            # of cleared volume, since real virtuals clear against nodal prices
            virt_supply_itm=float(df.virt_supply_itm.mean()),
            virt_demand_itm=float(df.virt_demand_itm.mean()),
            net_supply_raw=float(raw.mean()),
            share_net_supply_raw=float((raw > 0).mean()),
        )
        if "net_virtual_engine" in df:
            eng = df.net_virtual_engine
            out["net_virtual"].update(
                net_supply_engine=float(eng.mean()),
                share_net_supply_engine=float((eng > 0).mean()),
            )
    return out


def summarize(df: pd.DataFrame) -> dict:
    """Per-mode summaries from the long counterfactual table (one row per hour-mode)."""
    return {str(m): summarize_mode(g) for m, g in df.groupby("mode", sort=False)}


def engine_net_virtual(itm: dict, delta: float, mode: str) -> float:
    """Net virtual supply at the realised price as the engine weights it, in MW."""
    vs, vd = itm["virt_supply"], itm["virt_demand"]
    if mode == "all_supply":
        return vs * delta - vd
    if mode == "physical_only":
        return vs - vd
    return (vs - vd) * delta  # symmetric
