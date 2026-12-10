"""BP2 (caisopeia #1880): V172906, a large price impact from a nearly flat book.

Three measurements, each built from inputs already on disk:

  pivotal   (BP2-06)  For every virtual participant and hour: the MW it bids within a
                      band of the hour's clearing price, its position size, and whether
                      removing it changed the price (the leave-one-out run in
                      influence_sc_parts/). Then: does the near-margin MW explain how
                      often a participant is pivotal, and does position size?
  centre    (BP2-02)  Per participant x location x hour, the price where its buy and sell
                      bids meet. At locations the crosswalk names, compare that price
                      with the day-ahead price as a forecast of the 15-minute real-time
                      price.
  pnl       (BP2-01)  At the same named locations, clear each bid against the location's
                      own day-ahead LMP, settle on DA - RT, and compare with the same bids
                      moved so their centre sits on a naive forecast: yesterday's
                      real-time price at that location and hour.

BP2-05 is these last two for the partial imitators, in the same tables.

Inputs:
  data/derived/virtuals_hourly.parquet        bids, one row per step (psc, pnode, side,
                                              ts_gmt, mw, price)
  data/derived/influence_sc_parts/m*.parquet  leave-one-out; one row per PIVOTAL
                                              owner-hour, with the hour's base price
  data/derived/da_rt_spread_2025/             BP-01: da_lmp, rt_lmp by (ts_gmt, node)
  caisopeia data/processed/cb_bid_node_crosswalk_2025.parquet
                                              pseudo node -> node where node_id is filled
                                              (link_basis support_signature or
                                              mw_correlation) (CAISOPEIA env var
                                              points at the checkout)

Locations stay masked in everything this writes: outputs carry `pnode` (the published
pseudo node id) and never the node name, per the README's anonymity policy. The node
name is used only inside the join.

Run:  .venv/bin/python src/analysis/bp2_v172906.py [--only pivotal|centre|pnl|validate]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import CB_CLR, DERIVED  # noqa: E402
from db import connect  # noqa: E402

TARGET = 172906
IMITATORS = (233445, 365711, 214147, 441513, 189087, 203095)
FOCUS = (TARGET, *IMITATORS)

VIRT = DERIVED / "virtuals_hourly.parquet"
PARTS = DERIVED / "influence_sc_parts"
SPREAD = DERIVED / "da_rt_spread_2025"
CAISOPEIA = Path(os.environ.get("CAISOPEIA", Path.home() / "source/energy/caisopeia"))
XWALK = CAISOPEIA / "data/processed/cb_bid_node_crosswalk_2025.parquet"
# Since caisopeia #1877 the crosswalk fills node_id exactly where a link is accepted:
# by the support signature (grade exact_unique / nearest_unique) or by the MW-correlation
# resolver (link_basis mw_correlation: the DLAPs, hubs and aggregated PODs). `grade`
# alone misses the second kind, so the filter is on link_basis.
ACCEPTED = ("support_signature", "mw_correlation")

OUT = DERIVED / "bp2"
BANDS = (0.10, 0.50, 1.00, 2.00)            # $/MWh either side of the clearing price
AT_PRICE = 0.005                            # "at the price": same cent
MW_BINS = (0, 1e-9, 1, 2, 5, 10, 20, 50, 100, 200, np.inf)


# ---------------------------------------------------------------- BP2-06 pivotal

def participant_hours(con, virt: str, base: str, piv: str, where: str = "true") -> pd.DataFrame:
    """One row per (psc, ts_gmt): MW near the clearing price, position size, pivotal.

    `base` has (ts_gmt, p): the engine's clearing price that hour. `piv` has
    (psc, ts_gmt, impact) for the pivotal participant-hours only. Cleared here means
    in the money against the system price p, as in the leave-one-out run that defines
    pivotal, not against the location's price."""
    bands = ",\n".join(
        f"sum(mw) filter (where abs(price - p) <= {b}) as mw_{int(round(b * 100)):03d}"
        for b in BANDS)
    return con.sql(f"""
        with h as (
            select v.psc, v.ts_gmt,
                   sum(mw) as sub_gross,
                   sum(mw) filter (where side = 'supply') as s_sub,
                   sum(mw) filter (where side = 'demand') as d_sub,
                   sum(mw) filter (where side = 'supply' and price <= p) as s_itm,
                   sum(mw) filter (where side = 'demand' and price >= p) as d_itm,
                   sum(mw) filter (where abs(price - p) < {AT_PRICE}) as mw_at,
                   {bands}
            from (select * from {virt} where {where}) v join {base} b using (ts_gmt)
            group by all)
        select h.*, coalesce(i.impact, 0) as impact, i.psc is not null as pivotal
        from h left join {piv} i using (psc, ts_gmt)""").df().fillna(
        {c: 0.0 for c in ["s_sub", "d_sub", "s_itm", "d_itm", "mw_at",
                          *[f"mw_{int(round(b * 100)):03d}" for b in BANDS]]})


def auc(score: np.ndarray, y: np.ndarray) -> float:
    """Rank AUC with ties at half credit (Mann-Whitney)."""
    y = np.asarray(y, bool)
    n1, n0 = y.sum(), (~y).sum()
    if n1 == 0 or n0 == 0:
        return float("nan")
    r = pd.Series(score).rank(method="average").to_numpy()
    return float((r[y].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def standardised(ph: pd.DataFrame, col: str, bins=MW_BINS) -> pd.DataFrame:
    """Observed vs expected pivotal hours per participant, where expected applies the
    pooled pivotal rate of each `col` bin to the participant's own hours. O/E near 1:
    `col` accounts for how often it is pivotal. Bins are left-closed on 0 only."""
    b = pd.cut(ph[col], bins=bins, right=True, include_lowest=True)
    rate = ph.groupby(b, observed=True).pivotal.mean()
    exp = b.map(rate).astype(float)
    g = ph.assign(_exp=exp).groupby("psc")
    return pd.DataFrame({"hours": g.size(), "observed": g.pivotal.sum(),
                         "expected": g._exp.sum()}).assign(
        oe=lambda d: d.observed / d.expected)


def curve(ph: pd.DataFrame, col: str, bins=MW_BINS) -> pd.DataFrame:
    """Pivotal frequency by bin, all participants, with the target's own hours beside."""
    b = pd.cut(ph[col], bins=bins, right=True, include_lowest=True)
    allp = ph.groupby(b, observed=True).pivotal.agg(["size", "mean"])
    t = ph[ph.psc == TARGET]
    tb = pd.cut(t[col], bins=bins, right=True, include_lowest=True)
    tgt = t.groupby(tb, observed=True).pivotal.agg(["size", "mean"])
    out = allp.join(tgt, rsuffix="_target", how="left")
    out.index = out.index.astype(str)
    return out.rename(columns={"size": "hours", "mean": "pivotal_rate",
                               "size_target": "hours_target",
                               "mean_target": "pivotal_rate_target"})


def logit(X: np.ndarray, y: np.ndarray, iters: int = 50) -> np.ndarray:
    """Plain IRLS logistic regression (no scipy); X includes the intercept column."""
    beta = np.zeros(X.shape[1])
    for _ in range(iters):
        eta = np.clip(X @ beta, -30, 30)
        p = 1 / (1 + np.exp(-eta))
        w = p * (1 - p) + 1e-12
        step = np.linalg.solve(X.T @ (X * w[:, None]), X.T @ (y - p))
        beta += step
        if np.max(np.abs(step)) < 1e-8:
            break
    return beta


def run_pivotal(con) -> dict:
    con.sql(f"""create or replace table base as
                select ts_gmt, any_value(base_price) p, count(distinct base_price) n_p
                from '{PARTS}/*.parquet' group by 1""")
    n_multi = con.sql("select count(*) from base where n_p > 1").fetchall()[0][0]
    con.sql(f"""create or replace table piv as
                select try_cast(substr(owner, 2) as bigint) psc, ts_gmt, impact
                from '{PARTS}/*.parquet' where is_virtual""")
    parts = []
    for m in range(1, 13):
        parts.append(participant_hours(con, f"'{VIRT}'", "base", "piv",
                                       where=f"month(ts_gmt) = {m}"))
        print(f"  pivotal month {m:02d}", flush=True)
    ph = pd.concat(parts, ignore_index=True)
    ph["itm_net"] = (ph.s_itm - ph.d_itm).abs()
    ph["itm_gross"] = ph.s_itm + ph.d_itm
    ph["sub_net"] = (ph.s_sub - ph.d_sub).abs()
    OUT.mkdir(parents=True, exist_ok=True)
    ph.to_parquet(OUT / "participant_hours.parquet", index=False)

    n_hours = con.sql(f"select count(distinct ts_gmt) from '{VIRT}'").fetchall()[0][0]
    n_base = con.sql("select count(*) from base").fetchall()[0][0]
    near = ["mw_at", *[f"mw_{int(round(b * 100)):03d}" for b in BANDS]]
    size = ["itm_net", "itm_gross", "sub_gross", "sub_net"]
    y = ph.pivotal.to_numpy()

    aucs = {c: auc(ph[c].to_numpy(), y) for c in near + size}
    oe = {c: standardised(ph, c).loc[TARGET].to_dict() for c in near + size}
    # O/E for every participant under the primary band and under net cleared size
    table = (standardised(ph, "mw_050").add_suffix("_near")
             .join(standardised(ph, "itm_net")[["expected", "oe"]].add_suffix("_size")))
    table.to_parquet(OUT / "pivotal_oe_by_participant.parquet")

    # joint logistic: does size add anything once near-margin MW is in, and vice versa
    def z(c):
        v = np.log1p(ph[c].to_numpy())
        return (v - v.mean()) / v.std()
    X = np.column_stack([np.ones(len(ph)), z("mw_050"), z("itm_net"), z("sub_gross")])
    beta = logit(X, y.astype(float))
    eta = X @ beta
    joint = {"coef_std_log1p": dict(zip(["intercept", "mw_050", "itm_net", "sub_gross"],
                                        map(float, beta))),
             "auc_joint": auc(eta, y)}

    curves = {c: curve(ph, c).reset_index().to_dict(orient="records")
              for c in ("mw_050", "itm_net")}
    t = ph[ph.psc == TARGET]
    big = table[table.hours_near >= 1000]
    return {
        "hours_with_virtual_bids": int(n_hours),
        "hours_with_base_price": int(n_base),
        "hours_with_more_than_one_base_price": int(n_multi),
        "participant_hours": int(len(ph)),
        "participants": int(ph.psc.nunique()),
        "pivotal_participant_hours": int(ph.pivotal.sum()),
        "target": {
            "hours_present": int(len(t)), "pivotal_hours": int(t.pivotal.sum()),
            "median_mw_at": float(t.mw_at.median()),
            "median_mw_050": float(t.mw_050.median()),
            "median_itm_net": float(t.itm_net.median()),
            "median_sub_gross": float(t.sub_gross.median()),
            "rank_by_median_mw_050": int((ph.groupby("psc").mw_050.median()
                                          .rank(ascending=False))[TARGET]),
            "rank_by_median_itm_net": int((ph.groupby("psc").itm_net.median()
                                           .rank(ascending=False))[TARGET]),
        },
        "auc_single": aucs,
        "target_oe": oe,
        "joint_logit": joint,
        "oe_spread_participants_1000h": {
            "n": int(len(big)),
            "near_oe_p10_p50_p90": [float(x) for x in big.oe_near.quantile([.1, .5, .9])],
            "size_oe_p10_p50_p90": [float(x) for x in big.oe_size.quantile([.1, .5, .9])],
        },
        "curves": curves,
    }


# ---------------------------------------------------------------- BP2-02 / BP2-01

def location_hours(con, virt: str, xwalk: str, spread: str, psc: tuple, where: str = "true"):
    """Create table `lh`: one row per (psc, pnode, ts_gmt) at a named location.

    centre = midpoint of the highest buy price and the lowest sell price, defined only
    where both sides are bid; gap = sell_min - buy_max (0: one price, both sides).
    Cleared is judged against the LOCATION's day-ahead LMP: supply at or below it,
    demand at or above it. pnl = (s_clr - d_clr) * (da - rt).
    Benchmark: every step moved by (rt_yday - centre), i.e. the same bids centred on
    yesterday's real-time price at that location and hour; only where both exist.
    That is the issue's benchmark, and it LOOKS AHEAD: day-ahead bids for day D close
    on the morning of D-1, before most of D-1's real-time prices exist. benchmark 2
    (`_b2`) centres on the real-time price 48 hours earlier, which is fully known at
    submission."""
    ids = ",".join(map(str, psc))
    con.sql(f"""
        create or replace table lh as
        with v as (select * from {virt} where psc in ({ids}) and {where}),
        x as (select pseudo_node_id pnode, node_id from {xwalk}
              where link_basis in {ACCEPTED} and node_id is not null),
        c as (select psc, pnode, ts_gmt,
                     max(price) filter (where side = 'demand') buy_max,
                     min(price) filter (where side = 'supply') sell_min
              from v group by all),
        s as (select v.*, x.node_id, c.buy_max, c.sell_min,
                     (c.buy_max + c.sell_min) / 2 as centre,
                     sp.da_lmp da, sp.rt_lmp rt, y.rt_lmp rt_yday, y2.rt_lmp rt_lag48
              from v join x using (pnode) join c using (psc, pnode, ts_gmt)
              left join {spread} sp on sp.node = x.node_id and sp.ts_gmt = v.ts_gmt
              left join {spread} y on y.node = x.node_id
                                   and y.ts_gmt = v.ts_gmt - interval 24 hour
              left join {spread} y2 on y2.node = x.node_id
                                   and y2.ts_gmt = v.ts_gmt - interval 48 hour),
        t as (select *, price + (rt_yday - centre) as price_b,
                        price + (rt_lag48 - centre) as price_b2 from s)
        select psc, pnode, ts_gmt, any_value(node_id) node_id,
               any_value(buy_max) buy_max, any_value(sell_min) sell_min,
               any_value(centre) centre, any_value(da) da, any_value(rt) rt,
               any_value(rt_yday) rt_yday, any_value(rt_lag48) rt_lag48,
               coalesce(sum(mw) filter (where side = 'supply'), 0) s_sub,
               coalesce(sum(mw) filter (where side = 'demand'), 0) d_sub,
               coalesce(sum(mw) filter (where side = 'supply' and price <= da), 0) s_clr,
               coalesce(sum(mw) filter (where side = 'demand' and price >= da), 0) d_clr,
               coalesce(sum(mw) filter (where side = 'supply' and price_b <= da), 0) s_clr_b,
               coalesce(sum(mw) filter (where side = 'demand' and price_b >= da), 0) d_clr_b,
               coalesce(sum(mw) filter (where side = 'supply' and price_b2 <= da), 0) s_clr_b2,
               coalesce(sum(mw) filter (where side = 'demand' and price_b2 >= da), 0) d_clr_b2
        from t group by psc, pnode, ts_gmt""")
    con.sql("""create or replace table lh as
               select *, sell_min - buy_max gap,
                      (s_clr - d_clr) * (da - rt) pnl,
                      (s_clr_b - d_clr_b) * (da - rt) pnl_b,
                      (s_clr_b2 - d_clr_b2) * (da - rt) pnl_b2,
                      month(timezone('America/Los_Angeles', ts_gmt::timestamptz)) month_pt,
                      cast(timezone('America/Los_Angeles', ts_gmt::timestamptz) as date) day_pt
               from lh""")


def skill_by_location(lh: pd.DataFrame, min_days: int = 30) -> pd.DataFrame:
    """Per (psc, pnode): the centre and the DA price as forecasts of RT.

    skill = 1 - sum|centre - rt| / sum|da - rt| (positive: the centre is closer).
    hit = the trade the centre implies (buy if centre > da, sell if below) is on the
    side RT moved to (rt > da, rt < da); ties on either comparison are left out.
    z: day-clustered (one mean per Pacific day), against the participant's pooled hit
    rate, so autocorrelation inside a day does not inflate it."""
    d = lh.dropna(subset=["centre", "da", "rt"]).copy()
    d["ae_c"], d["ae_da"] = (d.centre - d.rt).abs(), (d.da - d.rt).abs()
    dirn, move = np.sign(d.centre - d.da), np.sign(d.rt - d.da)
    d["hit"] = np.where((dirn != 0) & (move != 0), (dirn == move).astype(float), np.nan)
    pooled = d.groupby("psc").hit.mean()
    day = d.groupby(["psc", "pnode", "day_pt"]).hit.mean().dropna().reset_index()
    dz = day.groupby(["psc", "pnode"]).hit.agg(["mean", "std", "size"]).rename(
        columns={"mean": "hit_day_mean", "std": "hit_day_sd", "size": "days"})
    g = d.groupby(["psc", "pnode"])
    out = pd.DataFrame({"hours": g.size(), "hit": g.hit.mean(),
                        "mae_centre": g.ae_c.mean(), "mae_da": g.ae_da.mean()})
    out["skill"] = 1 - out.mae_centre / out.mae_da
    out = out.join(dz)
    base = out.index.get_level_values("psc").map(pooled).to_numpy()
    out["z_hit"] = (out.hit_day_mean - base) / (out.hit_day_sd / np.sqrt(out.days))
    out.loc[out.days < min_days, "z_hit"] = np.nan
    return out


def bonferroni_z(n: int, alpha: float = 0.05) -> float:
    """Two-sided normal critical value for alpha / n, by bisection on erfc."""
    from math import erfc, sqrt
    target, lo, hi = alpha / max(n, 1), 0.0, 40.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if erfc(mid / sqrt(2)) > target:
            lo = mid
        else:
            hi = mid
    return hi


def bench2(d: pd.DataFrame) -> dict:
    """Actual vs the 48-hour-lag benchmark on the location-hours where both exist."""
    b = d.dropna(subset=["centre", "rt_lag48", "da", "rt"])
    c, cb = (b.s_clr + b.d_clr).sum(), (b.s_clr_b2 + b.d_clr_b2).sum()
    loc = b.groupby("pnode")[["pnl", "pnl_b2"]].sum()
    return {"comparison_set2_location_hours": int(len(b)),
            "pnl_per_mwh_actual_on_comparison_set2": float(b.pnl.sum() / c) if c else None,
            "pnl_per_mwh_benchmark2_lag48": float(b.pnl_b2.sum() / cb) if cb else None,
            "pnl_usd_actual_on_comparison_set2": float(b.pnl.sum()),
            "pnl_usd_benchmark2_lag48": float(b.pnl_b2.sum()),
            "share_locations_in_profit_actual_set2": float((loc.pnl > 0).mean()) if len(loc) else None,
            "share_locations_in_profit_benchmark2":
                float((loc.pnl_b2 > 0).mean()) if len(loc) else None}


def run_centre_pnl(con) -> dict:
    con.sql(f"create or replace view sp as select ts_gmt, node, da_lmp, rt_lmp "
            f"from '{SPREAD}/*.parquet'")
    frames = []
    for m in range(1, 13):
        lo = pd.Timestamp(2025, m, 1)
        hi = lo + pd.offsets.MonthBegin(1)
        location_hours(con, f"'{VIRT}'", f"'{XWALK}'", "sp", FOCUS,
                       where=f"ts_gmt >= '{lo}' and ts_gmt < '{hi}'")
        frames.append(con.sql("select * exclude (node_id) from lh").df())
        print(f"  centre/pnl month {m:02d}", flush=True)
    lh = pd.concat(frames, ignore_index=True)
    lh.to_parquet(OUT / "location_hours_named.parquet", index=False)

    # coverage: named share of each participant's submitted MW, all locations
    ids = ",".join(map(str, FOCUS))
    cov = con.sql(f"""
        select psc, sum(mw) sub_all,
               sum(mw) filter (where x.pseudo_node_id is not null) sub_named
        from '{VIRT}' v left join (select pseudo_node_id from '{XWALK}'
                                   where link_basis in {ACCEPTED} and node_id is not null) x
             on v.pnode = x.pseudo_node_id
        where psc in ({ids}) group by 1""").df().set_index("psc")
    cov["named_share"] = cov.sub_named / cov.sub_all

    sk = skill_by_location(lh)
    sk.to_parquet(OUT / "skill_by_location.parquet")

    # BP2-01 by location x Pacific month
    lm = (lh.assign(clr=lh.s_clr + lh.d_clr, clr_b=lh.s_clr_b + lh.d_clr_b,
                    clr_b2=lh.s_clr_b2 + lh.d_clr_b2)
          .groupby(["psc", "pnode", "month_pt"])[["pnl", "pnl_b", "pnl_b2", "clr", "clr_b",
                                                   "clr_b2"]].sum())
    lm["pnl_per_mwh"] = lm.pnl / lm.clr.replace(0, np.nan)
    lm["pnl_b_per_mwh"] = lm.pnl_b / lm.clr_b.replace(0, np.nan)
    lm["pnl_b2_per_mwh"] = lm.pnl_b2 / lm.clr_b2.replace(0, np.nan)
    lm.to_parquet(OUT / "pnl_by_location_month.parquet")

    summary = {}
    for p in FOCUS:
        d = lh[lh.psc == p]
        both = d.dropna(subset=["centre", "rt_yday", "da", "rt"])
        priced = d.dropna(subset=["da", "rt"])
        s = sk.loc[p] if p in sk.index.get_level_values(0) else sk.iloc[:0]
        tested = s.dropna(subset=["z_hit"])
        zc = bonferroni_z(len(tested))
        loc_year = priced.groupby("pnode").pnl.sum()
        loc_b = both.groupby("pnode")[["pnl", "pnl_b"]].sum()
        clr, clr_b = (priced.s_clr + priced.d_clr).sum(), (both.s_clr_b + both.d_clr_b).sum()
        clr_both = (both.s_clr + both.d_clr).sum()
        summary[f"V{p}"] = {
            "named_share_of_submitted_mw": float(cov.named_share.get(p, np.nan)),
            "named_location_hours": int(len(d)),
            "share_two_sided": float(d.centre.notna().mean()) if len(d) else None,
            "share_one_price": float((d.gap == 0).mean()) if len(d) else None,
            "locations": int(d.pnode.nunique()),
            # BP2-01
            "pnl_usd": float(priced.pnl.sum()),
            "cleared_mwh": float(clr),
            "pnl_per_mwh": float(priced.pnl.sum() / clr) if clr else None,
            "share_locations_in_profit": float((loc_year > 0).mean()) if len(loc_year) else None,
            "comparison_set_location_hours": int(len(both)),
            "pnl_per_mwh_actual_on_comparison_set":
                float(both.pnl.sum() / clr_both) if clr_both else None,
            "pnl_per_mwh_benchmark": float(both.pnl_b.sum() / clr_b) if clr_b else None,
            "pnl_usd_actual_on_comparison_set": float(both.pnl.sum()),
            "pnl_usd_benchmark": float(both.pnl_b.sum()),
            "share_locations_in_profit_benchmark":
                float((loc_b.pnl_b > 0).mean()) if len(loc_b) else None,
            **bench2(d),
            # BP2-02
            "hit_rate": float(s.hit.mul(s.hours).sum() / s.hours[s.hit.notna()].sum())
            if len(s) else None,
            "skill_pooled": float(1 - (s.mae_centre * s.hours).sum() / (s.mae_da * s.hours).sum())
            if len(s) else None,
            "locations_tested": int(len(tested)),
            "share_locations_skill_positive": float((s.skill > 0).mean()) if len(s) else None,
            "skill_p10_p50_p90": [float(x) for x in s.skill.quantile([.1, .5, .9])]
            if len(s) else None,
            "bonferroni_z": zc,
            "outlying_high": [int(i) for i in tested.index[tested.z_hit > zc]],
            "outlying_low": [int(i) for i in tested.index[tested.z_hit < -zc]],
        }
    summary["target_detail"] = target_detail(lh[lh.psc == TARGET], sk.loc[TARGET],
                                              summary[f"V{TARGET}"]["outlying_high"])
    return summary


def target_detail(lh: pd.DataFrame, sk: pd.DataFrame, outliers: list) -> dict:
    """Where V172906's named-location profit comes from: by side, by Pacific month, how
    concentrated across locations, and the profile of the outlying-hit locations."""
    loc = lh.groupby("pnode").agg(pnl=("pnl", "sum"))
    s = loc.pnl.sort_values(ascending=False)
    tot = s.sum()
    mo = lh.assign(clr=lh.s_clr + lh.d_clr).groupby("month_pt")[["pnl", "clr"]].sum()
    mo["pnl_per_mwh"] = mo.pnl / mo.clr
    out = sk.loc[outliers].join(loc)[["hours", "days", "hit", "skill", "z_hit", "pnl"]]
    return {
        "pnl_supply_side": float((lh.s_clr * (lh.da - lh.rt)).sum()),
        "pnl_demand_side": float((-lh.d_clr * (lh.da - lh.rt)).sum()),
        "cleared_mwh_supply": float(lh.s_clr.sum()),
        "cleared_mwh_demand": float(lh.d_clr.sum()),
        "pnl_share_top10_locations": float(s.head(10).sum() / tot),
        "pnl_share_top50_locations": float(s.head(50).sum() / tot),
        "pnl_share_top_decile_locations": float(s.head(len(s) // 10).sum() / tot),
        "pnl_gains_at_profitable_locations": float(s[s > 0].sum()),
        "pnl_losses_at_losing_locations": float(s[s < 0].sum()),
        "months_in_profit": int((mo.pnl > 0).sum()),
        "by_month": mo.reset_index().to_dict(orient="records"),
        "outlier_pnl_share": float(out.pnl.sum() / tot) if len(out) else 0.0,
        "outliers": out.reset_index().to_dict(orient="records"),
    }


# ---------------------------------------------------------------- validation

def run_validate(con, month: int = 1) -> dict:
    """Cleared-at-location against the published per-node cleared MW (ENE_CB_CLR_MW),
    all participants, one month, named locations. The published series is one number
    per node-hour, so its sign convention is read off the fit, not assumed."""
    lo = pd.Timestamp(2025, month, 1)
    hi = lo + pd.offsets.MonthBegin(1)
    con.sql(f"create or replace view sp as select ts_gmt, node, da_lmp, rt_lmp "
            f"from '{SPREAD}/month={month:02d}.parquet'")
    allpsc = tuple(r[0] for r in con.sql(f"select distinct psc from '{VIRT}'").fetchall())
    location_hours(con, f"'{VIRT}'", f"'{XWALK}'", "sp", allpsc,
                   where=f"ts_gmt >= '{lo}' and ts_gmt < '{hi}'")
    df = con.sql(f"""
        with ours as (select node_id node, ts_gmt, sum(s_clr) s, sum(d_clr) d
                      from lh group by all),
        pub as (select NODE_ID node,
                       strptime(INTERVALSTARTTIME_GMT, '%Y-%m-%dT%H:%M:%S%z')::timestamp ts_gmt,
                       sum(MW) mw from '{CB_CLR}' where MARKET_RUN_ID = 'DAM' group by all)
        select ours.*, pub.mw from ours left join pub using (node, ts_gmt)""").df()
    df["net"] = df.s - df.d
    m = df.dropna(subset=["mw"])
    return {"month": month, "node_hours": int(len(df)), "with_published": int(len(m)),
            "corr_net_vs_published": float(np.corrcoef(m.net, m.mw)[0, 1]),
            "corr_abs": float(np.corrcoef(m.net.abs(), m.mw.abs())[0, 1]),
            "median_abs_err_vs_published": float((m.net - m.mw).abs().median()),
            "median_abs_err_flipped": float((-m.net - m.mw).abs().median()),
            "share_exact_within_0p01": float(((m.net - m.mw).abs() < 0.01).mean())}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=["pivotal", "centre", "pnl", "validate"])
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    con = connect(threads=2, memory="3GB")
    path = OUT / "bp2_summary.json"
    res = json.loads(path.read_text()) if path.exists() else {}
    res["inputs"] = {"crosswalk": str(XWALK), "link_basis": list(ACCEPTED),
                     "influence_parts": str(PARTS), "virtuals": str(VIRT)}
    if args.only in (None, "validate"):
        res["validate"] = run_validate(con)
        print(json.dumps(res["validate"], indent=1))
    if args.only in (None, "pivotal"):
        res["pivotal"] = run_pivotal(con)
    if args.only in (None, "centre", "pnl"):
        res["centre_pnl"] = run_centre_pnl(con)
    path.write_text(json.dumps(res, indent=1, default=float))
    print(json.dumps({k: v for k, v in res.items() if k != "pivotal"}, indent=1, default=float))
    if "pivotal" in res:
        print(json.dumps({k: v for k, v in res["pivotal"].items() if k != "curves"},
                         indent=1, default=float))


if __name__ == "__main__":
    main()
