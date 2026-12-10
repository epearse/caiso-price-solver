"""BP3: V186155 and the far-out-of-the-money ladders, 2025 (caisopeia #1881).

Steps, each writing under data/derived/bp3/ (gitignored) and a JSON summary there:

  clear     BP3-01. Clear every 2025 virtual block against the day-ahead LMP at its own
            location instead of the hourly system energy price (MCE). Validated against
            what CAISO publishes: net cleared MW per node-hour (ENE_CB_CLR_MW) and gross
            cleared supply and demand per hour (ISO_TOT_SPLY_MW / ISO_TOT_DMD_MW).
  pnl       BP3-02. Profit and loss on the location-cleared position, by month and side,
            and separately in the hours the participant sets the system price.
  dating    BP3-03. Daily series of submitted supply, locations and bid distance, 2024-2025,
            with break dates found by binary segmentation.
  marginal  BP3-05. Does the position benefit from the price in the hours it sets it,
            against placebo hours.
  ladders   BP3-06. Cleared hours, what they earned, and worst-case hourly exposure for
            the far-out-of-the-money supply ladders.

BP3-04 (2024 nodal limits) lives in bp3_nodal_limits.py, since its inputs are caisopeia's.

Locations: a pseudo node is named by caisopeia's `cb_bid_node_crosswalk_2025.parquet`
(#1876) only where that crosswalk's grade accepts the link (`node_id` not null). Every
other block is cleared against MCE, as before, and carries `basis = 'sys'`, so every
number below can be split by how its price was found. Nothing is filled or dropped.

Clearing rule, unchanged from bidder_patterns.py except for the price: a supply block
clears when its price is at or below the price, a demand block when at or above. A block
priced exactly at the price may be partly cleared in fact; it is counted whole, and the
published-award check measures what that and every other approximation costs.

Participant numbers are CAISO's masked pseudonyms. Nothing here names a participant, and
nothing here clears anyone.

Run:  .venv/bin/python src/analysis/bp3_v186155.py clear|pnl|dating|marginal|ladders
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import CB_AWARDS, CB_CLR, DERIVED  # noqa: E402
from db import connect  # noqa: E402

CAISOPEIA = Path(os.environ.get("CAISOPEIA", Path.home() / "source/energy/caisopeia"))
XW = {y: CAISOPEIA / f"data/processed/cb_bid_node_crosswalk_{y}.parquet" for y in (2024, 2025)}
VIRTUALS = DERIVED / "virtuals_hourly.parquet"
VIRTUALS_2024 = DERIVED / "virtuals_hourly_2024.parquet"
SPREAD = DERIVED / "da_rt_spread_2025" / "*.parquet"
MCE = DERIVED / "mce_hourly.parquet"
MCE_2024 = DERIVED / "mce_hourly_2024.parquet"
SETTERS = DERIVED / "price_setter_sc_parts" / "*.parquet"
INFLUENCE = DERIVED / "influence_sc_parts" / "*.parquet"
OUT = DERIVED / "bp3"

SUBJECT = 186155
# BP3-06's ladders, and V233445 from the write-up's comparison table.
LADDERS = (143600, 214147, 184269)
DETAIL = (SUBJECT, *LADDERS, 233445)


def _con():
    con = connect(threads=4, memory="6GB")
    OUT.mkdir(parents=True, exist_ok=True)
    return con


def _dump(name: str, obj: dict) -> Path:
    p = OUT / f"{name}.json"
    p.write_text(json.dumps(obj, indent=2, default=float) + "\n")
    return p


# ---------------------------------------------------------------- BP3-01 clear
def blocks_view(con, lo: str | None = None, hi: str | None = None) -> None:
    """`blk`: every 2025 virtual block with its location price, MCE fallback and flags.

    With `lo`/`hi`, only blocks whose UTC hour is in [lo, hi): nodal_clearing.py
    (BP-03) builds a month at a time, since the whole year in one `cb` table puts the
    iMac into memory warn."""
    window = f"where v.ts_gmt >= '{lo}' and v.ts_gmt < '{hi}'" if lo else ""
    con.execute(f"""
        create or replace temp table xw as
        select pseudo_node_id as pnode, node_id as node, grade
        from read_parquet('{XW[2025]}')
    """)
    con.execute(f"""
        create or replace temp view blk as
        select v.psc, v.pnode, v.ts_gmt, v.side, v.mw, v.price,
               x.node, x.grade, s.da_lmp, s.rt_lmp, s.spread_lmp, m.mce,
               case when s.da_lmp is not null then 'loc' else 'sys' end as basis,
               coalesce(s.da_lmp, m.mce) as ref
        from read_parquet('{VIRTUALS}') v
        left join xw x using (pnode)
        left join read_parquet('{SPREAD}') s on s.node = x.node and s.ts_gmt = v.ts_gmt
        left join read_parquet('{MCE}') m on m.ts_gmt = v.ts_gmt
        {window}
    """)
    clr = lambda p: (f"case when side = 'supply' and price <= {p} then mw "
                     f"when side = 'demand' and price >= {p} then mw else 0 end")
    con.execute(f"""
        create or replace temp table cb as
        select *, {clr('ref')} as clr_loc, {clr('mce')} as clr_sys
        from blk
    """)


def clear() -> dict:
    con = _con()
    blocks_view(con)
    sgn = "case when side = 'supply' then 1 else -1 end"
    # One row per participant x hour x side x basis: the table every later step reads.
    con.execute(f"""
        copy (
          select psc, ts_gmt, side, basis,
                 sum(mw) sub_mw, sum(clr_sys) clr_sys_mw, sum(clr_loc) clr_loc_mw,
                 count(distinct pnode) n_loc,
                 sum(clr_loc * {sgn} * spread_lmp) pnl_loc,
                 sum(case when clr_loc > 0 and spread_lmp is null then clr_loc else 0 end)
                     clr_unpriced_mw
          from cb group by all
        ) to '{OUT}/psc_hour_2025.parquet' (format parquet)
    """)
    # Block detail for the participants this issue is about.
    con.execute(f"""
        copy (select * from cb where psc in {DETAIL})
        to '{OUT}/blocks_detail_2025.parquet' (format parquet)
    """)

    # Check 1: net cleared per named node-hour against the published award.
    con.execute(f"""
        create or replace temp table est as
        select node, ts_gmt,
               sum(case when side='supply' then clr_loc else -clr_loc end) est_loc,
               sum(case when side='supply' then clr_sys else -clr_sys end) est_sys,
               sum(case when side='supply' then mw else 0 end) sub_sup,
               sum(case when side='demand' then mw else 0 end) sub_dem
        from cb where basis = 'loc' group by all
    """)
    con.execute(f"""
        create or replace temp table pub as
        select NODE_ID node,
               strptime(INTERVALSTARTTIME_GMT, '%Y-%m-%dT%H:%M:%S%z')::timestamp ts_gmt,
               sum(MW) pub
        from read_parquet('{CB_CLR}') group by all
    """)
    # The sign of the published net is measured, not assumed.
    node_check = con.execute("""
        with j as (select e.*, coalesce(p.pub, 0) pub from est e left join pub p using (node, ts_gmt))
        select count(*) n,
               corr(est_loc, pub) r_loc, corr(est_sys, pub) r_sys,
               avg((abs(est_loc - pub) <= 0.1)::int) within01_loc,
               avg((abs(est_sys - pub) <= 0.1)::int) within01_sys,
               avg((abs(-est_loc - pub) <= 0.1)::int) within01_loc_flipped,
               sum(abs(est_loc - pub)) / sum(abs(pub)) rel_abs_err_loc,
               sum(abs(est_sys - pub)) / sum(abs(pub)) rel_abs_err_sys,
               avg((pub > sub_sup + 0.01 or pub < -sub_dem - 0.01)::int) pub_outside_envelope
        from j
    """).df().iloc[0].to_dict()

    # Check 2: gross cleared per hour, all locations (basis 'sys' rows included as such).
    hour = con.execute(f"""
        with e as (
          select ts_gmt,
                 sum(case when side='supply' then clr_loc else 0 end) sup_loc,
                 sum(case when side='demand' then clr_loc else 0 end) dem_loc,
                 sum(case when side='supply' then clr_sys else 0 end) sup_sys,
                 sum(case when side='demand' then clr_sys else 0 end) dem_sys
          from cb group by 1),
        p as (
          select strptime(INTERVALSTARTTIME_GMT, '%Y-%m-%dT%H:%M:%S%z')::timestamp ts_gmt,
                 max(case when XML_DATA_ITEM='ISO_TOT_SPLY_MW' then MW end) sup_pub,
                 max(case when XML_DATA_ITEM='ISO_TOT_DMD_MW' then MW end) dem_pub
          from read_parquet('{CB_AWARDS}') where MARKET_RUN_ID='DAM' group by 1)
        select * from e join p using (ts_gmt) order by ts_gmt
    """).df()
    hour_check = {
        "hours": len(hour),
        **{f"{k}_ann_twh": float(hour[k].sum() / 1e6) for k in
           ("sup_loc", "sup_sys", "sup_pub", "dem_loc", "dem_sys", "dem_pub")},
        **{f"{k}_median_abs_pct_err": float(
            ((hour[f"{k[:3]}_{k[4:]}"] - hour[f"{k[:3]}_pub"]).abs() / hour[f"{k[:3]}_pub"]).median() * 100)
           for k in ("sup_loc", "sup_sys", "dem_loc", "dem_sys")},
    }
    cover = con.execute("""
        select psc = ? subj, basis, side, sum(mw) mw from cb group by all
    """, [SUBJECT]).df()
    res = {"node_hour_check": node_check, "hour_check": hour_check,
           "basis_mix": cover.to_dict(orient="records")}
    res["subject"] = subject_split(con)
    _dump("clear", res)
    return res


def subject_split(con) -> dict:
    """The write-up's split table for V186155, re-measured on both prices, plus monthly."""
    d = con.execute(f"""
        select month(timezone('America/Los_Angeles', ts_gmt::timestamptz)) m, side, basis,
               sum(sub_mw) sub, sum(clr_sys_mw) clr_sys, sum(clr_loc_mw) clr_loc
        from read_parquet('{OUT}/psc_hour_2025.parquet') where psc = {SUBJECT}
        group by all order by all
    """).df()
    year = d.groupby("side")[["sub", "clr_sys", "clr_loc"]].sum()
    by_basis = d.groupby(["side", "basis"])[["sub", "clr_sys", "clr_loc"]].sum()
    month = d.groupby(["m", "side"])[["sub", "clr_sys", "clr_loc"]].sum().unstack("side")
    return {"year": year.to_dict(orient="index"),
            "by_basis": {f"{a}/{b}": r for (a, b), r in by_basis.to_dict(orient="index").items()},
            "month_mwh": {int(m): {f"{c}_{s}": float(v) for (c, s), v in r.items()}
                          for m, r in month.iterrows()}}


PT = "timezone('America/Los_Angeles', ts_gmt::timestamptz)"
PH = f"read_parquet('{OUT}/psc_hour_2025.parquet')"


def _marginal(con) -> pd.DataFrame:
    """(owner, ts_gmt) for every virtual block at the system clearing price."""
    return con.execute(f"""
        select distinct owner, ts_gmt from read_parquet('{SETTERS}') where is_virtual
    """).df()


# ---------------------------------------------------------------- BP3-02 pnl
def pnl() -> dict:
    """Location-cleared profit and loss: cleared MW x (DA LMP - RT FMM LMP), signed by side.
    Gross of CAISO's virtual-bid charges and of any uplift allocated to virtual supply."""
    con = _con()
    m = _marginal(con)
    con.register("mh", m[m.owner == f"V{SUBJECT}"][["ts_gmt"]])
    d = con.execute(f"""
        select month({PT}) m, side, (ts_gmt in (select ts_gmt from mh)) sets_price,
               sum(clr_loc_mw) clr_mwh, sum(pnl_loc) pnl,
               -- clr_unpriced_mw already holds the 'sys' rows: their spread is null.
               sum(clr_unpriced_mw) unpriced_mwh,
               sum(case when basis = 'sys' then clr_loc_mw else 0 end) unnamed_mwh
        from {PH} where psc = {SUBJECT} group by all order by all
    """).df()
    d["half"] = np.where(d.m < 6, "Jan-May", "Jun-Dec")

    def tab(keys):
        g = d.groupby(keys)[["clr_mwh", "pnl", "unpriced_mwh", "unnamed_mwh"]].sum()
        g["pnl_per_priced_mwh"] = g.pnl / (g.clr_mwh - g.unpriced_mwh)
        return g

    month_side = tab(["m", "side"])
    month = tab(["m"])
    half_side = tab(["half", "side"])
    half_marg = tab(["half", "sets_price"])
    marg = tab(["sets_price"])
    res = {
        "year_pnl": float(d.pnl.sum()),
        "year_clr_mwh": float(d.clr_mwh.sum()),
        "year_unpriced_mwh": float(d.unpriced_mwh.sum()),
        "year_unnamed_mwh": float(d.unnamed_mwh.sum()),
        "month": {int(k): v for k, v in month.to_dict(orient="index").items()},
        "month_side": {f"{a}/{b}": v for (a, b), v in month_side.to_dict(orient="index").items()},
        "half_side": {f"{a}/{b}": v for (a, b), v in half_side.to_dict(orient="index").items()},
        "half_sets_price": {f"{a}/{b}": v for (a, b), v in half_marg.to_dict(orient="index").items()},
        "sets_price": {str(k): v for k, v in marg.to_dict(orient="index").items()},
        "marginal_hours": int(len(con.execute("select * from mh").df())),
    }
    _dump("pnl", res)
    return res


# ---------------------------------------------------------------- BP3-03 dating
def binseg(y: np.ndarray, min_seg: int = 7, max_k: int = 8) -> list[int]:
    """Greedy binary segmentation on the mean. A split is kept while its drop in squared
    error exceeds 3 log(n) times the noise variance, the variance read robustly off
    first differences (MAD), so a slow drift does not count as noise."""
    n = len(y)
    dif = np.diff(y)
    sigma2 = (1.4826 * np.median(np.abs(dif - np.median(dif)))) ** 2 / 2
    pen = 3 * np.log(n) * max(sigma2, 1e-12)
    c1 = np.concatenate([[0], np.cumsum(y)])
    c2 = np.concatenate([[0], np.cumsum(y * y)])
    sse = lambda a, b: (c2[b] - c2[a]) - (c1[b] - c1[a]) ** 2 / (b - a)
    cuts = [0, n]
    for _ in range(max_k):
        best = (0.0, None)
        for a, b in zip(cuts[:-1], cuts[1:]):
            for t in range(a + min_seg, b - min_seg + 1):
                g = sse(a, b) - sse(a, t) - sse(t, b)
                if g > best[0]:
                    best = (g, t)
        if best[1] is None or best[0] < pen:
            break
        cuts = sorted(cuts + [best[1]])
    return cuts[1:-1]


def dating() -> dict:
    con = _con()
    frames = []
    for src, mce in ((VIRTUALS_2024, MCE_2024), (VIRTUALS, MCE)):
        frames.append(con.execute(f"""
            select date({PT}) d,
                   sum(case when side='supply' then mw else 0 end) sup_mwh,
                   sum(case when side='demand' then mw else 0 end) dem_mwh,
                   count(distinct pnode) n_loc,
                   median(case when side='supply' then price - mce end) sup_dist,
                   median(case when side='demand' then price - mce end) dem_dist,
                   count(distinct ts_gmt) n_hours
            from read_parquet('{src}') v join read_parquet('{mce}') m using (ts_gmt)
            where psc = {SUBJECT} group by 1
        """).df())
    daily = (pd.concat(frames).groupby("d").agg(
        sup_mwh=("sup_mwh", "sum"), dem_mwh=("dem_mwh", "sum"), n_loc=("n_loc", "max"),
        sup_dist=("sup_dist", "first"), dem_dist=("dem_dist", "first"), n_hours=("n_hours", "sum"))
        .sort_index())
    daily.index = pd.to_datetime(daily.index)
    full = pd.date_range(daily.index.min(), "2025-12-31", freq="D")
    daily = daily.reindex(full)
    daily[["sup_mwh", "dem_mwh", "n_loc", "n_hours"]] = daily[["sup_mwh", "dem_mwh", "n_loc", "n_hours"]].fillna(0)
    daily.index.name = "d"
    daily.to_parquet(OUT / "dating_daily.parquet")

    out = {"first_day": str(daily.index[daily.n_hours > 0][0].date()),
           "inactive_days": int((daily.n_hours == 0).sum())}
    series = {"sup_mwh": np.log1p(daily.sup_mwh), "dem_mwh": np.log1p(daily.dem_mwh),
              "n_loc": np.log1p(daily.n_loc), "sup_dist": daily.sup_dist.ffill().bfill()}
    breaks = {}
    for k, s in series.items():
        y = s.to_numpy(dtype=float)
        cuts = binseg(y)
        segs = [0, *cuts, len(y)]
        raw = daily[k].to_numpy(dtype=float)
        breaks[k] = [{"date": str(daily.index[c].date()),
                      "before_mean": float(np.nanmean(raw[a:c])),
                      "after_mean": float(np.nanmean(raw[c:b]))}
                     for a, c, b in zip(segs[:-2], segs[1:-1], segs[2:])]
    out["breaks"] = breaks
    # Threshold crossings, which date a jump without a model.
    h1 = daily.loc["2025-01-01":"2025-05-31"]
    out["crossings"] = {
        "first_2025_day_supply_over_3x_janmay_median": _first(daily.loc["2025":], "sup_mwh", 3 * h1.sup_mwh.median()),
        "janmay_median_supply_mwh_per_day": float(h1.sup_mwh.median()),
        "first_2025_day_locations_over_1000": _first(daily.loc["2025":], "n_loc", 1000),
        "first_2025_day_locations_over_2x_janmay_max": _first(daily.loc["2025":], "n_loc", 2 * h1.n_loc.max()),
        "janmay_max_locations_per_day": float(h1.n_loc.max()),
    }
    _dump("dating", out)
    return out


def _first(df: pd.DataFrame, col: str, thr: float) -> str | None:
    hit = df.index[df[col] > thr]
    return str(hit[0].date()) if len(hit) else None


# ---------------------------------------------------------------- BP3-05 marginal
def marginal(n_boot: int = 500, min_hours: int = 100) -> dict:
    """Is the position on the side that gains, more often when the participant sets the price?

    Position N = net cleared supply at location prices (MW; negative = net purchase).
    Gain is measured two ways:
      price   the participant's leave-one-out effect on the system price, I = price with
              its bids minus price without, has the sign that pays its position:
              I * N > 0 (a net seller whose bids raise the price, or a net buyer whose
              bids lower it). Hours with no measured effect (|I| = 0) are dropped.
      profit  the location-cleared position made money that hour (pnl > 0).
    Placebo: the same participant's hours in which a different block sets the price,
    reweighted to the marginal hours' mix of strata (sign of N x quartile of |N| x
    Jan-May / Jun-Dec), so the comparison holds the position and the period fixed. The
    interval is a day-block bootstrap. Every virtual price setter with >= `min_hours`
    marginal hours gets the same test, which is the population V186155 is read against.
    """
    con = _con()
    pos = con.execute(f"""
        select 'V' || psc::varchar owner, ts_gmt, date({PT}) d, month({PT}) m,
               sum(case when side='supply' then clr_loc_mw else -clr_loc_mw end) n,
               sum(coalesce(pnl_loc, 0)) pnl
        from {PH} group by all
    """).df()
    inf = con.execute(f"select owner, ts_gmt, impact from read_parquet('{INFLUENCE}') where is_virtual").df()
    mh = _marginal(con)
    mh["marg"] = True
    df = pos.merge(inf, on=["owner", "ts_gmt"], how="left").merge(mh, on=["owner", "ts_gmt"], how="left")
    df["marg"] = df.marg.fillna(False).astype(bool)
    df = df[df.n.abs() > 1e-6]
    df["fav_price"] = np.where(df.impact.fillna(0) != 0, (df.impact * df.n > 0).astype(float), np.nan)
    df["fav_profit"] = (df.pnl > 0).astype(float)
    df["half"] = (df.m >= 6).astype(int)

    def strat(g: pd.DataFrame) -> pd.DataFrame:
        g = g.copy()
        q = g.n.abs().rank(pct=True)
        g["s"] = (np.sign(g.n).astype(int).astype(str) + "_" + np.ceil(q * 4).clip(1, 4).astype(int).astype(str)
                  + "_" + g.half.astype(str))
        return g

    def lift(g: pd.DataFrame, col: str) -> tuple[float, float, float, int]:
        h = g[g[col].notna()]
        mm, nm = h[h.marg], h[~h.marg]
        if len(mm) == 0:
            return (np.nan, np.nan, np.nan, 0)
        w = mm.s.value_counts(normalize=True)
        r_nm = nm.groupby("s")[col].mean()
        ok = w.index.intersection(r_nm.index)
        rate_m = mm[mm.s.isin(ok)][col].mean()
        rate_p = float((w[ok] / w[ok].sum() * r_nm[ok]).sum())
        return (float(rate_m), rate_p, float(rate_m - rate_p), int(mm.s.isin(ok).sum()))

    owners = mh.owner.value_counts()
    owners = owners[owners >= min_hours].index
    rows = []
    for o in owners:
        g = strat(df[df.owner == o])
        for col in ("fav_price", "fav_profit"):
            rm, rp, l, n = lift(g, col)
            rows.append({"owner": o, "measure": col, "rate_marginal": rm, "rate_placebo": rp,
                         "lift": l, "n_marginal": n})
    pop = pd.DataFrame(rows)
    pop.to_parquet(OUT / "marginal_population.parquet")

    g = strat(df[df.owner == f"V{SUBJECT}"])
    days = g.d.unique()
    rng = np.random.default_rng(1881)
    by_day = {d: x for d, x in g.groupby("d")}
    boot = {"fav_price": [], "fav_profit": []}
    for _ in range(n_boot):
        s = pd.concat([by_day[d] for d in rng.choice(days, len(days))])
        for col in boot:
            boot[col].append(lift(s, col)[2])
    subj = {}
    for col in boot:
        rm, rp, l, n = lift(g, col)
        b = np.array(boot[col])
        others = pop[(pop.measure == col) & (pop.owner != f"V{SUBJECT}")].lift.dropna()
        subj[col] = {"rate_marginal": rm, "rate_placebo": rp, "lift": l, "n_marginal": n,
                     "ci95": [float(np.nanpercentile(b, 2.5)), float(np.nanpercentile(b, 97.5))],
                     "others_n": int(len(others)),
                     "others_lift_median": float(others.median()),
                     "others_share_with_higher_lift": float((others >= l).mean())}
    # Unconditional: how often the position is on the paying side at all.
    subj["base_rates"] = {"fav_price_all_hours": float(g.fav_price.mean()),
                          "fav_profit_all_hours": float(g.fav_profit.mean()),
                          "hours_with_position": int(len(g)),
                          "marginal_hours_with_position": int(g.marg.sum()),
                          "net_position_mw_median_marginal": float(g[g.marg].n.median()),
                          "net_position_mw_median_other": float(g[~g.marg].n.median())}
    res = {"subject": subj, "population": pop.to_dict(orient="records")}
    _dump("marginal", res)
    return res


# ---------------------------------------------------------------- BP3-06 ladders
def ladders() -> dict:
    """Cleared hours, earnings, and worst-case hourly exposure on the supply ladders.

    Exposure is an upper bound on one hour's loss if every submitted supply block cleared:
    a block that clears day-ahead earns at least its own price, so its loss is at most
    mw x (RT - price). RT is put at two observed levels, never at an asserted cap:
      node_max  the highest hourly FMM LMP seen at that block's own location in 2025
      sys_max   the highest hourly FMM LMP seen at any award location in 2025
    node_max needs a named location; sys_max applies to every block.
    """
    con = _con()
    con.execute(f"""
        create or replace temp table nmax as
        select node, max(rt_lmp) rt_node_max from read_parquet('{SPREAD}') group by 1
    """)
    sysmax = con.execute("select max(rt_node_max) from nmax").fetchone()[0]
    con.execute(f"""
        create or replace temp table b as
        select d.*, n.rt_node_max from read_parquet('{OUT}/blocks_detail_2025.parquet') d
        left join nmax n using (node) where d.psc in {(*LADDERS, SUBJECT)}
    """)
    hours = con.execute(f"""
        select psc, ts_gmt,
               sum(case when side='supply' then mw else 0 end) sub_sup,
               sum(case when side='supply' then clr_loc else 0 end) clr_sup,
               sum(case when side='demand' then clr_loc else 0 end) clr_dem,
               sum(clr_loc * (case when side='supply' then 1 else -1 end) * spread_lmp) pnl,
               sum(case when side='supply' and rt_node_max is not null
                        then mw * greatest(0, rt_node_max - price) else 0 end) exp_node,
               sum(case when side='supply' then mw * greatest(0, {sysmax} - price) else 0 end) exp_sys,
               sum(case when side='supply' and rt_node_max is null then mw else 0 end) sup_unnamed,
               median(case when side='supply' then price - mce end) sup_dist
        from b group by all
    """).df()
    hours.to_parquet(OUT / "ladders_hourly.parquet")
    out = {"rt_sys_max": float(sysmax)}
    for p, g in hours.groupby("psc"):
        cl = g[g.clr_sup > 0]
        worst = g.loc[g.pnl.idxmin()] if g.pnl.notna().any() else None
        top = cl.nlargest(5, "pnl")[["ts_gmt", "clr_sup", "pnl"]]
        out[f"V{p}"] = {
            "hours_submitting_supply": int((g.sub_sup > 0).sum()),
            "supply_mw_per_active_hour": float(g[g.sub_sup > 0].sub_sup.mean()),
            "median_supply_dist_from_mce": float(g.sup_dist.median()),
            "hours_supply_cleared": int(len(cl)),
            "cleared_supply_mwh": float(cl.clr_sup.sum()),
            "share_cleared": float(g.clr_sup.sum() / g.sub_sup.sum()),
            "pnl_total": float(g.pnl.sum()),
            "pnl_in_supply_cleared_hours": float(cl.pnl.sum()),
            "pnl_per_cleared_mwh": float(cl.pnl.sum() / cl.clr_sup.sum()) if len(cl) else None,
            "top5_hours_pnl_share": float(top.pnl.sum() / cl.pnl.sum()) if len(cl) and cl.pnl.sum() else None,
            "top5_hours": [{"ts_gmt": str(r.ts_gmt), "clr_mw": float(r.clr_sup), "pnl": float(r.pnl)}
                           for r in top.itertuples()],
            "worst_realised_hour": (None if worst is None else
                                    {"ts_gmt": str(worst.ts_gmt), "pnl": float(worst.pnl),
                                     "clr_sup": float(worst.clr_sup)}),
            "exposure_node_max": {"max": float(g.exp_node.max()), "p99": float(g.exp_node.quantile(.99)),
                                  "median_active": float(g[g.sub_sup > 0].exp_node.median()),
                                  "at": str(g.loc[g.exp_node.idxmax()].ts_gmt)},
            "exposure_sys_max": {"max": float(g.exp_sys.max()), "p99": float(g.exp_sys.quantile(.99)),
                                 "median_active": float(g[g.sub_sup > 0].exp_sys.median())},
            "unnamed_supply_share": float(g.sup_unnamed.sum() / g.sub_sup.sum()),
        }
    _dump("ladders", out)
    return out


STEPS = {"clear": clear, "pnl": pnl, "dating": dating, "marginal": marginal, "ladders": ladders}

if __name__ == "__main__":
    step = sys.argv[1] if len(sys.argv) > 1 else "clear"
    out = STEPS[step]()
    print(json.dumps(out, indent=2, default=float)[:6000])
