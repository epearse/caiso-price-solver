"""Derate-mode robustness check on the exported 120-hour bundle.

Reads only `web/public/data/hours/*.json`, so it runs without the raw CAISO extract
or any derived table. For each exported hour and each derate mode it re-fits the
derate, clears with and without virtual bids, and summarises the price effect.

This is evidence about the *sign*, not the magnitude. The 120 hours are a stratified
sample that deliberately includes each month's price and load extremes
(`export_static.pick_hours`), so its means are not the full-year means: under the
legacy mode the sample gives about +$3.14 where the full year gives +$1.42. Only a
full-year run of `analysis/counterfactual.py` settles the magnitudes.

    python src/analysis/derate_sample.py            # print the table
    python src/analysis/derate_sample.py --write    # also write cf_modes_sample.json
"""
from __future__ import annotations

import glob
import json

import numpy as np
import pandas as pd

import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from engine.clearing import DERATE_MODES, Stack, clear, fit_delta, in_the_money
from analysis.cf_summary import COST_LABEL, engine_net_virtual, summarize

ROOT = pathlib.Path(__file__).resolve().parents[2]
BUNDLE = ROOT / "web" / "public" / "data"


def stack_from_hour_file(h: dict) -> Stack:
    ov = np.array(h["owner_virtual"], bool)
    owners = np.array(h["owners"], object)
    types = np.array(h["owner_type"], object)
    so, do = np.array(h["supply"]["o"], int), np.array(h["demand"]["o"], int)
    return Stack(
        supply_mw=np.array(h["supply"]["m"], float), supply_price=np.array(h["supply"]["p"], float),
        demand_mw=np.array(h["demand"]["m"], float), demand_price=np.array(h["demand"]["p"], float),
        supply_owner=owners[so], demand_owner=owners[do],
        supply_virtual=ov[so], demand_virtual=ov[do],
        supply_type=types[so], demand_type=types[do],
    )


def hour_delta(h: dict, st: Stack, mode: str) -> float:
    """The derate the browser will use for this hour and mode.

    A current bundle carries one fitted derate per mode (`deltas`, fitted on the raw
    stack; null where none is valid). A bundle exported before the modes existed has
    only the legacy `delta`, and the other modes are fitted on the exported stack -
    exactly what `staticSource.ts` does for such a bundle.
    """
    if "deltas" in h:
        d = h["deltas"].get(mode)
        return float("nan") if d is None else float(d)
    if mode == "all_supply":
        return float(h["delta"])
    return fit_delta(st, float(h["actual_mce"]), mode)


def hourly(bundle: pathlib.Path = BUNDLE) -> pd.DataFrame:
    """Long table: one row per exported hour and derate mode."""
    rows = []
    for f in sorted(glob.glob(str(bundle / "hours" / "*.json"))):
        h = json.load(open(f))
        if h.get("actual_mce") is None:
            continue
        st, p_star = stack_from_hour_file(h), float(h["actual_mce"])
        nv = st.without_virtuals()
        itm = in_the_money(st, p_star)
        ts = pd.Timestamp(h["ts"])
        for mode in DERATE_MODES:
            d = hour_delta(h, st, mode)
            rec = dict(ts_gmt=ts, month=ts.month, mode=mode, delta=d, actual_mce=p_star,
                       iso_load=h.get("iso_load"),
                       virt_supply_itm=itm["virt_supply"], virt_demand_itm=itm["virt_demand"])
            if np.isfinite(d):
                w, wo = clear(st, d, mode), clear(nv, d, mode)
                rec.update(price_with=w.price, price_without=wo.price,
                           delta_price=w.price - wo.price,
                           qty_with=w.quantity, qty_without=wo.quantity,
                           net_virtual_engine=engine_net_virtual(itm, d, mode))
            else:
                rec.update(price_with=np.nan, price_without=np.nan, delta_price=np.nan)
            rows.append(rec)
    return pd.DataFrame(rows)


def build(bundle: pathlib.Path = BUNDLE) -> dict:
    df = hourly(bundle)
    modes = summarize(df)
    for m, g in df.groupby("mode"):
        miss = (g.price_with - g.actual_mce).abs().dropna()
        modes[m]["reproduction"] = dict(median_abs_miss=float(miss.median()),
                                        worst_abs_miss=float(miss.max()))
    return dict(
        scope="sample",
        n_hours=int(df.ts_gmt.nunique()),
        cost_label=COST_LABEL,
        caveat=("Stratified 120-hour sample that over-represents each month's price and "
                "load extremes. Evidence about the sign of the effect, not its size."),
        modes=modes,
    )


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true",
                    help="write web/public/data/cf_modes_sample.json")
    args = ap.parse_args()

    out = build()
    print(f"{out['n_hours']} exported hours   ({out['cost_label']})\n")
    print(f"{'mode':15s} {'mean':>8s} {'median':>8s} {'load-wtd':>9s} {'share>0':>8s} "
          f"{'skipped':>8s} {'worst miss':>11s} {'net virt (engine)':>18s}")
    for m, s in out["modes"].items():
        o, nv = s["overall"], s["net_virtual"]
        print(f"{m:15s} {o['mean']:+8.3f} {o['median']:+8.3f} {o['load_weighted_mean']:+9.3f} "
              f"{o['share_positive']:8.3f} {o['n_skipped']:8d} "
              f"{s['reproduction']['worst_abs_miss']:11.3f} {nv['net_supply_engine']:+15.0f} MW")
    nv = out["modes"]["all_supply"]["net_virtual"]
    print(f"\nundiscounted net virtual supply at the realised price: "
          f"{nv['net_supply_raw']:+.0f} MW mean, net supply in "
          f"{nv['share_net_supply_raw']:.0%} of hours")
    if args.write:
        def clean(o):
            if isinstance(o, dict):
                return {k: clean(v) for k, v in o.items()}
            if isinstance(o, list):
                return [clean(v) for v in o]
            if isinstance(o, float):
                return None if not np.isfinite(o) else round(o, 4)
            return o
        p = BUNDLE / "cf_modes_sample.json"
        p.write_text(json.dumps(clean(out), separators=(",", ":")))
        print(f"\nwrote {p}")
