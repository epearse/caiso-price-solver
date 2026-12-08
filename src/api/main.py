"""FastAPI application exposing the CAISO price surrogate."""
from __future__ import annotations

import json
from typing import List, Optional

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from config import DERIVED, MODELS, ROOT
from api import service
from analysis.cf_summary import COST_LABEL, summarize
from engine.clearing import (DEFAULT_DERATE_MODE, DERATE_MODES, LEGACY_DERATE_MODE,
                             check_mode, mode_suffix)

app = FastAPI(title="CAISO DAM Price Surrogate", version="1.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


class ScenarioIn(BaseModel):
    remove_virtuals: bool = False
    remove_owners: List[str] = []
    supply_price_shift: float = 0.0
    demand_price_shift: float = 0.0
    supply_mw_scale: float = 1.0
    demand_mw_scale: float = 1.0
    delta_override: Optional[float] = None
    derate_mode: str = DEFAULT_DERATE_MODE


def _analysis_mode(stem: str, mode: Optional[str] = None) -> Optional[str]:
    """Which derate mode a per-mode sweep table is available in.

    `stem` is a filename with `{sfx}` where the mode suffix goes. An explicit mode is
    honoured or missing; otherwise the default mode is preferred and the legacy table
    (built before the modes existed) is the fallback. The caller reports which one
    was served, so a legacy ranking is never passed off as the default treatment.
    """
    for m in ([check_mode(mode)] if mode else [DEFAULT_DERATE_MODE, LEGACY_DERATE_MODE]):
        if (DERIVED / stem.format(sfx=mode_suffix(m))).exists():
            return m
    return None


def _clean(o):
    """NaN/Inf are not valid JSON; send null instead."""
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        f = float(o)
        return None if not np.isfinite(f) else round(f, 4)
    if isinstance(o, (np.integer,)):
        return int(o)
    return o


@app.get("/api/meta")
def meta():
    f = service.artifacts()["features"]
    sysm = json.loads((MODELS / "system_metrics.json").read_text())
    nodm = json.loads((MODELS / "nodal_metrics.json").read_text())
    return _clean(dict(
        hours=len(f),
        first_hour=str(f.ts_gmt.min()), last_hour=str(f.ts_gmt.max()),
        # nodes actually carried by the model, not every row of the dimension table
        n_nodes=int(len(service.artifacts()["node_stats"])),
        n_geo_nodes=int(service.artifacts()["node_dim"].lat.notna().sum()),
        system_metrics=sysm, nodal_metrics=nodm,
        derate=dict(
            modes=list(DERATE_MODES), default=DEFAULT_DERATE_MODE,
            # the treatment each precomputed sweep on disk was actually run under
            analysis={f"{kind}_{lvl}": _analysis_mode(stem.format(lvl=lvl, sfx="{sfx}"))
                      for kind, stem in (("influence", "influence_{lvl}{sfx}_agg.parquet"),
                                         ("pricesetter", "price_setter_{lvl}{sfx}_agg.parquet"))
                      for lvl in ("sc", "res")},
        ),
    ))


@app.get("/api/modelspec")
def modelspec():
    return _clean(service.model_spec())


@app.get("/api/hours")
def hours(month: Optional[int] = None):
    f = service.artifacts()["features"]
    if month:
        f = f[f.month == month]
    out = f[["ts_gmt", "actual_mce", "iso_load", "raw_lambda", "delta"]].copy()
    out["ts"] = out.ts_gmt.astype(str)
    return _clean(out.drop(columns=["ts_gmt"]).to_dict("records"))


@app.post("/api/clear/{ts}")
def clear_hour(ts: str, sc: ScenarioIn):
    try:
        r = service.run_hour(ts, service.Scenario(
            remove_virtuals=sc.remove_virtuals,
            remove_owners=tuple(sc.remove_owners),
            supply_price_shift=sc.supply_price_shift,
            demand_price_shift=sc.demand_price_shift,
            supply_mw_scale=sc.supply_mw_scale,
            demand_mw_scale=sc.demand_mw_scale,
            delta_override=sc.delta_override,
            derate_mode=sc.derate_mode))
    except ValueError as e:
        raise HTTPException(404, str(e))
    nodes = r.pop("nodes")
    geo = nodes[nodes.lat.notna()]
    r["nodes"] = _clean(geo.to_dict("records"))
    r["node_summary"] = _clean(dict(
        n_total=int(len(nodes)), n_mapped=int(len(geo)),
        mae=float((nodes.lmp_hat - nodes.lmp_actual).abs().mean()),
        mean_pred=float(nodes.lmp_hat.mean()), mean_actual=float(nodes.lmp_actual.mean()),
        p05=float(nodes.lmp_hat.quantile(0.05)), p95=float(nodes.lmp_hat.quantile(0.95)),
    ))
    return _clean(r)


@app.get("/api/owners/{ts}")
def owners(ts: str, level: str = "sc"):
    st = service.hour_stack(ts, level)
    s = pd.DataFrame({"owner": st.supply_owner, "mw": st.supply_mw})
    d = pd.DataFrame({"owner": st.demand_owner, "mw": st.demand_mw})
    agg = (s.groupby("owner").mw.sum().rename("supply_mw").to_frame()
             .join(d.groupby("owner").mw.sum().rename("demand_mw"), how="outer")
             .fillna(0.0).reset_index())
    agg["is_virtual"] = agg.owner.str.startswith("V")
    agg["total_mw"] = agg.supply_mw + agg.demand_mw
    return _clean(agg.sort_values("total_mw", ascending=False).to_dict("records"))


@app.get("/api/counterfactual/virtual")
def cf_virtual():
    """With/without-virtuals counterfactual, summarised per derate mode.

    The top-level `overall` / `monthly` / `series` are the legacy `all_supply` result
    in its original shape, so the number published before the modes existed stays
    directly comparable. `modes` carries every mode, with the load-weighted figures.
    """
    p = DERIVED / "cf_virtual.parquet"
    if not p.exists():
        raise HTTPException(404, "counterfactual not built")
    df = pd.read_parquet(p)
    if "mode" not in df.columns:      # table built before the derate modes existed
        df["mode"] = LEGACY_DERATE_MODE
    if "iso_load" not in df.columns:
        df["iso_load"] = np.nan
    df["ts"] = df.ts_gmt.astype(str)

    out = dict(default_mode=DEFAULT_DERATE_MODE, cost_label=COST_LABEL, scope="full_year",
               modes=summarize(df))
    ok = df.dropna(subset=["delta_price"])
    # hourly effects per mode, for the distribution plot
    out["series_by_mode"] = {m: [round(float(v), 2) for v in g.delta_price]
                             for m, g in ok.groupby("mode", sort=False)}
    legacy = ok[ok["mode"] == LEGACY_DERATE_MODE]
    if len(legacy):
        monthly = legacy.groupby("month").delta_price.agg(
            ["mean", "std", "min", "max", "count"]).reset_index()
        dp = legacy.delta_price
        out.update(
            overall=dict(mean=float(dp.mean()), median=float(dp.median()),
                         sd=float(dp.std()), mean_abs=float(dp.abs().mean()),
                         pct_hours_moved=float((dp.abs() > 0.01).mean()),
                         p05=float(dp.quantile(.05)), p95=float(dp.quantile(.95)),
                         n=int(len(legacy))),
            monthly=monthly.to_dict("records"),
            series=legacy[["ts", "delta_price", "price_with", "price_without"]].to_dict("records"),
        )
    return _clean(out)


@app.get("/api/counterfactual/virtual/sample")
def cf_modes_sample():
    """Three-mode check on the 120 exported hours (`analysis/derate_sample.py`).

    Served so the UI can show that the sign depends on the derate treatment even
    where the full-year per-mode run has not been done. A sample, labelled as one.
    """
    p = ROOT / "web" / "public" / "data" / "cf_modes_sample.json"
    if not p.exists():
        raise HTTPException(404, "sample not built: python src/analysis/derate_sample.py --write")
    return json.loads(p.read_text())


@app.get("/api/influence/{level}")
def influence(level: str, top: int = 40, mode: Optional[str] = None):
    stem = f"influence_{level}{{sfx}}_agg.parquet"
    m = _analysis_mode(stem, mode)
    if m is None:
        raise HTTPException(404, f"influence_{level} not built yet")
    df = pd.read_parquet(DERIVED / stem.format(sfx=mode_suffix(m))).reset_index().head(top)
    return _clean(df.to_dict("records"))


@app.get("/api/pricesetter/{level}")
def price_setter(level: str, top: int = 40, mode: Optional[str] = None):
    """Who sits at the clearing price, and how that differs from who is pivotal."""
    m = _analysis_mode(f"price_setter_{level}{{sfx}}_agg.parquet", mode)
    if m is None:
        raise HTTPException(404, f"price_setter_{level} not built yet")
    sfx = mode_suffix(m)
    agg = pd.read_parquet(DERIVED / f"price_setter_{level}{sfx}_agg.parquet").reset_index()
    by_type = pd.read_parquet(DERIVED / f"price_setter_{level}{sfx}_bytype.parquet")
    by_hour = pd.read_parquet(DERIVED / f"price_setter_{level}{sfx}_byhour.parquet")
    contested = pd.read_parquet(DERIVED / f"price_setter_{level}{sfx}_contested.parquet")

    total_hours = float(agg.weighted_hours.sum()) or 1.0
    agg["share_of_hours"] = agg.weighted_hours / total_hours

    # The comparison that makes the distinction concrete: pivotal is not marginal.
    # Only compared within one derate mode - mixing treatments would not be like for like.
    inf_p = DERIVED / f"influence_{level}{sfx}_agg.parquet"
    comparison = []
    if inf_p.exists():
        inf = pd.read_parquet(inf_p).reset_index()[
            ["owner", "n_pivotal", "mean_abs_impact", "total_abs"]]
        m_ = agg.merge(inf, on="owner", how="outer")
        m_["weighted_hours"] = m_.weighted_hours.fillna(0.0)
        m_["n_pivotal"] = m_.n_pivotal.fillna(0)
        m_["mean_abs_impact"] = m_.mean_abs_impact.fillna(0.0)
        m_ = m_.sort_values("weighted_hours", ascending=False).head(top)
        comparison = m_[["owner", "weighted_hours", "share_of_hours", "n_pivotal",
                         "mean_abs_impact", "is_virtual", "main_res_type"]].to_dict("records")

    return _clean(dict(
        top=agg.head(top).to_dict("records"),
        by_type=by_type.to_dict("records"),
        by_hour=by_hour.to_dict("records"),
        contested=contested.to_dict("records"),
        comparison=comparison,
        n_setters=int(len(agg)),
        total_weighted_hours=total_hours,
        derate_mode=m,
    ))


@app.get("/api/validation")
def validation():
    sysp = pd.read_parquet(DERIVED / "system_test_preds.parquet")
    sysp["ts"] = sysp.ts_gmt.astype(str)
    return _clean(dict(system=sysp.drop(columns=["ts_gmt"]).to_dict("records")))
