"""Counterfactuals: what virtual bids do to price, and which bidders move it most.

Both questions are answered by *re-clearing* the market, not by perturbing a
regression input. Remove the bids, rebuild the curve, find the new intersection.

The derate is held at its **implied** value for each historical hour (fitted at the
realised price; see `engine.clearing.fit_delta`). Two reasons:

  * It is observed rather than predicted, so the "with virtuals" case lands on the
    published price up to bid-price granularity (median 2c, worst 25c over a sample of
    120 hours) and every reported difference is attributable to the bids removed rather
    than to model error. It cannot match to the cent in general: the engine clears at a
    *submitted bid price*, whereas CAISO's MCE is an LP dual that coincides with one
    only about a fifth of the time.
  * Holding it fixed is the ceteris paribus the model can offer: the derate stands for
    network limits and reserve obligations, which do not change because a virtual bid
    was or was not submitted.

**The answer depends on the derate mode, including its sign.** That physical story
does not apply to a financial bid, so which blocks the derate scales is a modelling
choice. Under the original `all_supply` treatment virtual supply is discounted to
about 70% while virtual demand counts in full, and removing virtuals mechanically
lowers the modelled price. The virtual counterfactual is therefore run in every mode
and reported side by side; leave-one-out influence takes `--derate-mode`, since
withholding a virtual owner has the same asymmetry.

What is measured is a day-ahead *system energy price* change, and (weighted by
`iso_load`) a day-ahead energy cost effect. It is not a procurement cost: there are
no real-time prices, uplift or congestion costs here, and commitment is frozen.

Bidder identifiers stay opaque throughout. `SCHEDULINGCOORDINATOR_SEQ` and
`RESOURCEBID_SEQ` are grouping keys only; nothing here maps them to a real firm.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from config import DERIVED
from db import connect
from analysis.cf_summary import COST_LABEL, engine_net_virtual, summarize
from engine.clearing import (DEFAULT_DERATE_MODE, DERATE_MODES, clear, delta_column,
                             in_the_money, mode_suffix)
from engine.loader import load_month


def load_deltas(feats: pd.DataFrame, mode: str) -> pd.Series:
    """Fitted derate per hour for one mode; NaN where no valid derate exists."""
    col = delta_column(mode)
    if col not in feats.columns:
        raise SystemExit(
            f"features_hourly.parquet has no '{col}' column - it predates the derate "
            f"modes. Rebuild it with: python src/models/build_features.py")
    return feats.set_index("ts_gmt")[col]


def virtual_counterfactual(con, feats: pd.DataFrame, modes=DERATE_MODES) -> pd.DataFrame:
    """Clear every hour twice per derate mode: full stack, and with virtuals removed.

    Returns a long table, one row per hour and mode. An hour with no valid derate in
    a mode is kept with NaN prices so the skip is counted rather than hidden.
    `iso_load` comes from `system_hourly.parquet` and is the only weight used for the
    cost figures - never the engine's cleared quantity.
    """
    deltas = {m: load_deltas(feats, m) for m in modes}
    mce = feats.set_index("ts_gmt")["actual_mce"]
    sysd = con.execute(
        f"select ts_gmt, iso_load, opr_hr from '{DERIVED}/system_hourly.parquet'"
    ).df().set_index("ts_gmt")

    rows = []
    for month in range(1, 13):
        stacks = load_month(con, month)
        for ts, st in stacks.items():
            p_star = mce.get(ts)
            if p_star is None or not np.isfinite(p_star):
                continue  # no published price: nothing to fit a derate against
            no_virt = st.without_virtuals()
            itm = in_the_money(st, float(p_star))
            load = float(sysd.iso_load.get(ts, np.nan))
            base = dict(
                ts_gmt=ts, month=month,
                opr_hr=int(sysd.opr_hr[ts]) if ts in sysd.index else -1,
                actual_mce=float(p_star), iso_load=load,
                virtual_supply=float(st.supply_mw[st.supply_virtual].sum()),
                virtual_demand=float(st.demand_mw[st.demand_virtual].sum()),
                virt_supply_itm=itm["virt_supply"], virt_demand_itm=itm["virt_demand"],
            )
            for mode in modes:
                d = deltas[mode].get(ts)
                rec = dict(base, mode=mode)
                if d is None or not np.isfinite(d):
                    rec.update(delta=np.nan, price_with=np.nan, price_without=np.nan,
                               delta_price=np.nan, qty_with=np.nan, qty_without=np.nan,
                               net_virtual_engine=np.nan, delta_cost_usd=np.nan)
                else:
                    d = float(d)
                    with_v = clear(st, delta=d, mode=mode)
                    no_v = clear(no_virt, delta=d, mode=mode)
                    dp = with_v.price - no_v.price
                    rec.update(delta=d, price_with=with_v.price, price_without=no_v.price,
                               delta_price=dp,
                               qty_with=with_v.quantity, qty_without=no_v.quantity,
                               net_virtual_engine=engine_net_virtual(itm, d, mode),
                               delta_cost_usd=dp * load)
                rows.append(rec)
        print(f"  virtual CF month {month:02d}", flush=True)
    return pd.DataFrame(rows)


def print_report(df: pd.DataFrame) -> None:
    """The per-mode report: everything needed to judge whether the sign is robust."""
    summ = summarize(df)
    print(f"\n{df.ts_gmt.nunique():,} hours with a published price")
    print(f"price effect of virtual bids, $/MWh (positive = virtuals raised the price)")
    print(f"dollar figures are the {COST_LABEL}; weight is iso_load\n")
    print(f"{'mode':15s} {'mean(unwtd)':>11s} {'median':>8s} {'load-wtd':>9s} {'share>0':>8s} "
          f"{'annual $M':>10s} {'n':>6s} {'skipped':>8s}")
    for m, s in summ.items():
        o = s["overall"]
        print(f"{m:15s} {o['mean']:+11.3f} {o['median']:+8.3f} {o['load_weighted_mean']:+9.3f} "
              f"{o['share_positive']:8.3f} {o['cost_usd'] / 1e6:+10.1f} {o['n']:6d} "
              f"{o['n_skipped']:8d}")

    any_mode = next(iter(summ.values()))["net_virtual"]
    print(f"\nnet virtual position at the realised system price (mean MW, + = net supply):")
    print(f"  undiscounted          {any_mode['net_supply_raw']:+9.0f}   "
          f"(net supply in {any_mode['share_net_supply_raw']:.1%} of hours)")
    for m, s in summ.items():
        nv = s["net_virtual"]
        print(f"  as engine, {m:13s} {nv['net_supply_engine']:+6.0f}   "
              f"(net supply in {nv['share_net_supply_engine']:.1%} of hours)")

    for key, title in (("monthly", "month"), ("by_hour", "opr_hr")):
        k = "month" if key == "monthly" else "opr_hr"
        print(f"\nby {title}: unweighted mean | load-weighted mean | cost $M, per mode")
        table = {}
        for m, s in summ.items():
            for r in s[key]:
                table.setdefault(r[k], {})[m] = r
        print(f"{title:>7s}  " + "  ".join(f"{m:>30s}" for m in summ))
        for g in sorted(table):
            cells = []
            for m in summ:
                r = table[g].get(m)
                cells.append(f"{'':>30s}" if r is None else
                             f"{r['mean']:+8.2f} {r['load_weighted_mean']:+8.2f} "
                             f"{r['cost_usd'] / 1e6:+12.1f}")
            print(f"{g:7d}  " + "  ".join(cells))


def bidder_influence(con, deltas: pd.Series, owner_level: str,
                     hour_stride: int = 1, mode: str = DEFAULT_DERATE_MODE):
    """Leave-one-out price impact per anonymised bidder.

    For each hour and each bidder present, drop that bidder's entire submission
    (both sides) and re-clear. The signed price change is their marginal influence
    on the system energy price in that hour.

    Results are flushed to one parquet per month rather than accumulated in a list:
    a full-year sweep produces millions of pivotal rows and holding them all in
    memory pushes an 8 GB machine into swap.
    """
    out_dir = DERIVED / f"influence_{owner_level}{mode_suffix(mode)}_parts"
    out_dir.mkdir(parents=True, exist_ok=True)
    for old_part in out_dir.glob("*.parquet"):
        old_part.unlink()

    total = 0
    for month in range(1, 13):
        stacks = load_month(con, month, owner_level=owner_level)
        rows = []
        for i, (ts, st) in enumerate(sorted(stacks.items())):
            if i % hour_stride:
                continue
            d = deltas.get(ts)
            if d is None or not np.isfinite(d):
                continue
            d = float(d)
            base = clear(st, delta=d, mode=mode).price
            owners = pd.unique(np.concatenate([st.supply_owner, st.demand_owner]))
            for o in owners:
                sub = st.without_owner(o)
                if sub.supply_mw.size == 0 or sub.demand_mw.size == 0:
                    continue
                p = clear(sub, delta=d, mode=mode).price
                if p == base:
                    continue  # non-pivotal this hour; skip to keep the table small
                s_mw = float(st.supply_mw[st.supply_owner == o].sum())
                d_mw = float(st.demand_mw[st.demand_owner == o].sum())
                rows.append(dict(ts_gmt=ts, month=month, owner=str(o),
                                 base_price=base, price_without=p,
                                 impact=base - p, supply_mw=s_mw, demand_mw=d_mw,
                                 is_virtual=str(o).startswith("V")))
        if rows:
            pd.DataFrame(rows).to_parquet(out_dir / f"m{month:02d}.parquet", index=False)
        total += len(rows)
        del rows, stacks
        print(f"  {owner_level} LOO [{mode}] month {month:02d} ({total:,} pivotal rows)",
              flush=True)

    return out_dir


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--what", choices=["virtual", "sc", "res"], required=True)
    ap.add_argument("--stride", type=int, default=1)
    ap.add_argument("--derate-mode", choices=DERATE_MODES, default=DEFAULT_DERATE_MODE,
                    help="derate treatment for the leave-one-out sweeps (sc / res). "
                         "The virtual counterfactual always runs every mode.")
    args = ap.parse_args()

    con = connect(threads=4)
    feats = pd.read_parquet(DERIVED / "features_hourly.parquet")

    if args.what == "virtual":
        df = virtual_counterfactual(con, feats)
        df.to_parquet(DERIVED / "cf_virtual.parquet", index=False)
        print_report(df)
    else:
        mode = args.derate_mode
        deltas = load_deltas(feats, mode)
        n_skip = int((deltas.isna() & feats.set_index("ts_gmt").actual_mce.notna()).sum())
        print(f"derate mode {mode}: {n_skip} priced hours skipped (no valid derate)")
        parts = bidder_influence(con, deltas.dropna(), args.what, args.stride, mode)
        # Aggregate in SQL: the resource-level sweep is millions of rows and does not
        # need to pass through pandas to be summarised.
        agg = con.execute(f"""
            select owner,
                   count(*)              as n_pivotal,
                   avg(impact)           as mean_impact,
                   avg(abs(impact))      as mean_abs_impact,
                   sum(abs(impact))      as total_abs,
                   max(impact)           as max_impact,
                   min(impact)           as min_impact,
                   any_value(is_virtual) as is_virtual,
                   avg(supply_mw)        as avg_supply_mw,
                   avg(demand_mw)        as avg_demand_mw
            from '{parts}/*.parquet'
            group by owner order by total_abs desc
        """).df().set_index("owner")
        agg.to_parquet(DERIVED / f"influence_{args.what}{mode_suffix(mode)}_agg.parquet")
        n = con.execute(f"select count(*) from '{parts}/*.parquet'").fetchone()[0]
        print(f"\n{n:,} pivotal bidder-hours across {len(agg):,} bidders")
        print(f"\ntop 20 bidders by total absolute price influence "
              f"({args.what} level, derate mode {mode}):")
        print(agg.head(20).round(3).to_string())
