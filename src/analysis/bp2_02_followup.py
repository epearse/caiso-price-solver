"""BP2-02 follow-up (caisopeia #1936), Part 1: are V172906's high-skill locations real?

BP2-02 (caisopeia #1880) found 21 of 1,463 locations where V172906's centre call is
right well above its pooled 52.8 %, on a day-clustered z against the pooled rate.
That z has two known weaknesses, both tested here:

  * persistence across days (congestion regimes lasting weeks) makes the day-clustered
    standard error too small;
  * the pooled rate is the wrong baseline for a single location: a location whose
    calls lean one way while real time sits on that side of day-ahead for months
    scores above the pooled rate with no skill.

Definitions are BP2-02's, unchanged (bp2_v172906.skill_by_location):
    call    = sign(centre - da)        buy if the centre is above day-ahead
    outcome = sign(rt - da)
    hit     = call == outcome, where both are non-zero; ties are left out
    statistic per location = the mean over Pacific days of the day's hit rate

1. Week-block placebo.  Within each location, whole Pacific weeks (Monday start) of the
   outcome are permuted against the calls, keeping the day of week and the hour since
   local midnight. Within-week persistence of both series survives; any true alignment
   does not. The same permutations are used at every location, so the cross-location
   dependence survives too and the null count above a line has the right spread.
   Per location:
       pl_mean, pl_sd   the placebo distribution of the statistic
       z_pl  = (obs - pl_mean) / pl_sd             any alignment at all
       z_rel = (obs - pl_mean - typical) / pl_sd   more than this participant's typical
                                                   location (typical = the day-weighted
                                                   mean of obs - pl_mean over all tested)
   A call and its outcome share the day-ahead price, so a fixed centre already gains
   from day-ahead's reversion; z_pl measures that too. z_rel is the outlier test.
   The family-wise line is the 95th percentile, over draws, of the largest standardised
   placebo statistic across all tested locations (a max-statistic test), so it allows
   for the multiple tests without assuming the locations are independent.

2. Out of sample.  The 21 are fixed by their real node_id from 2025 and re-tested on
   2024 (the 2024 pseudo-node ids at those nodes turn out to be the 2025 ones): the same
   definitions, prices and placebo, one by one at a Bonferroni line over 21 one-sided
   tests, and as a set: the mean of their z_rel against the placebo distribution of the
   same set's mean, draw by draw, which keeps the dependence between nearby nodes.
   There are no 2026 bids.

3. Regime control.  The expected hit rate is recomputed within strata of the location's
   own hours, so a location is credited only for calls right more often than the
   regime's own marginals would make them right:
       R0  the location                          (its own marginals, no regime)
       R1  x its day-ahead MCC band              (<-5, -5..-0.5, +-0.5, 0.5..5, >5 $/MWh)
       R2  x R1 x the hour's top binding DA constraint (largest |shadow price|, or none)
   In stratum s the expected hit rate under independence is
       p_s = (n_call+ n_out+ + n_call- n_out-) / n_s^2,
   and each hour's excess (hit - p_s) is averaged by day and day-clustered. Shift
   factors are not public, so R2 names the system's top constraint, not the one this
   node sits behind; R1 is the location-specific part.

Run:  .venv/bin/python src/analysis/bp2_02_followup.py [--draws 2000]
Out:  data/derived/bp2/followup/  (gitignored)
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
sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import DERIVED  # noqa: E402
from db import connect  # noqa: E402
from bp2_v172906 import ACCEPTED, TARGET, bonferroni_z, skill_by_location  # noqa: E402

CAISOPEIA = Path(os.environ.get("CAISOPEIA", Path.home() / "source/energy/caisopeia"))
XW = {y: CAISOPEIA / f"data/processed/cb_bid_node_crosswalk_{y}.parquet" for y in (2024, 2025)}
SHADOW = {2024: CAISOPEIA / "data/processed/shadow_prices_dam.parquet",
          2025: CAISOPEIA / "data/processed/shadow_prices_dam_2025.parquet"}
DA_2024 = CAISOPEIA / "data/raw/pnode/vb0_06_dam_lmp_2024.parquet"
RT_2024 = CAISOPEIA / "data/raw/pnode/vb0_06_rt15_lmp_2024"
VIRT_2024 = DERIVED / "virtuals_hourly_2024.parquet"
LH_2025 = DERIVED / "bp2/location_hours_named.parquet"
SPREAD_2025 = DERIVED / "da_rt_spread_2025"
OUT = DERIVED / "bp2/followup"
MIN_DAYS = 30
MCC_EDGES = (-np.inf, -5.0, -0.5, 0.5, 5.0, np.inf)

# BP2-02's 21 outlying locations (bp2_summary.json centre_pnl.outlying_high, at |z| > 4.14).
BP2_02_21 = (539109, 494824, 126739, 186230, 101106, 729034, 200434, 180898, 575611, 823591,
             265155, 173535, 847276, 244237, 153374, 130784, 179084, 114415, 704612, 199086,
             518647)


# ------------------------------------------------------------------ the data, per year

def frame_2025(con) -> pd.DataFrame:
    """BP2-02's own location-hours for V172906, with node_id and the DA MCC added."""
    con.sql(f"create or replace view sp as select ts_gmt, node, da_mcc, rt_lmp "
            f"from '{SPREAD_2025}/*.parquet'")
    return con.sql(f"""
        select l.pnode, x.node_id, l.ts_gmt, l.centre, l.da, l.rt, l.rt_lag48, sp.da_mcc
        from '{LH_2025}' l
        join (select pseudo_node_id pnode, node_id from '{XW[2025]}'
              where link_basis in {ACCEPTED} and node_id is not null) x using (pnode)
        left join sp on sp.node = x.node_id and sp.ts_gmt = l.ts_gmt
        where l.psc = {TARGET} and l.centre is not null""").df()


def frame_2024(con) -> pd.DataFrame:
    """The same location-hours for 2024, built from the 2024 virtuals, crosswalk and the
    grid day-ahead and 15-minute real-time LMP (hourly mean of the intervals)."""
    con.sql(f"""create or replace temp table x24 as
        select pseudo_node_id pnode, node_id from '{XW[2024]}'
        where link_basis in {ACCEPTED} and node_id is not null""")
    con.sql(f"""create or replace temp table c24 as
        select v.pnode, x.node_id, v.ts_gmt,
               max(price) filter (where side = 'demand') buy_max,
               min(price) filter (where side = 'supply') sell_min
        from '{VIRT_2024}' v join x24 x using (pnode)
        where v.psc = {TARGET} group by all""")
    con.sql("""create or replace temp table c24 as
               select *, (buy_max + sell_min) / 2 centre from c24
               where buy_max is not null and sell_min is not null""")
    con.sql(f"""create or replace temp table da24 as
        select Location node, Time::timestamp ts_gmt, LMP da, Congestion da_mcc
        from '{DA_2024}' where Location in (select node_id from x24)""")
    parts = []
    for m in sorted(p.name for p in RT_2024.iterdir() if p.name.startswith("month=")):
        parts.append(con.sql(f"""
            select Location node, date_trunc('hour', Time::timestamp) ts_gmt,
                   avg(LMP) rt, count(*) rt_n
            from '{RT_2024 / m}/*.parquet'
            where Location in (select node_id from x24) group by all""").df())
        print(f"  2024 real time {m}", flush=True)
    con.register("rt24_df", pd.concat(parts, ignore_index=True))
    con.sql("create or replace temp table rt24 as select * from rt24_df")
    return con.sql("""
        select c.pnode, c.node_id, c.ts_gmt, c.centre, d.da, r.rt, r2.rt rt_lag48, d.da_mcc,
               r.rt_n
        from c24 c
        left join da24 d on d.node = c.node_id and d.ts_gmt = c.ts_gmt
        left join rt24 r on r.node = c.node_id and r.ts_gmt = c.ts_gmt
        left join rt24 r2 on r2.node = c.node_id and r2.ts_gmt = c.ts_gmt - interval 48 hour
        where c.ts_gmt >= '2024-01-01 08:00' and c.ts_gmt < '2025-01-01 08:00'""").df()


def top_constraint(con, year: int) -> pd.DataFrame:
    """The DA constraint with the largest |shadow price| in each hour (UTC hour start)."""
    return con.sql(f"""
        select interval_start_utc::timestamp ts_gmt,
               arg_max(constraint_id, abs(shadow_price)) top_cnstr
        from '{SHADOW[year]}' where market_run_id = 'DAM' and shadow_price <> 0
        group by 1""").df()


def prepare(d: pd.DataFrame, year: int, top: pd.DataFrame) -> pd.DataFrame:
    """Calls, outcomes, the calendar keys and the regime keys, one row per location-hour."""
    d = d.dropna(subset=["centre", "da", "rt"]).copy()
    d["call"] = np.sign(d.centre - d.da).astype(int)
    d["out"] = np.sign(d.rt - d.da).astype(int)
    d["hit"] = np.where((d.call != 0) & (d.out != 0), (d.call == d.out).astype(float), np.nan)
    b = np.sign(d.rt_lag48 - d.da)
    d["hit_bench"] = np.where((b != 0) & (d.out != 0) & d.rt_lag48.notna(),
                             (b == d.out).astype(float), np.nan)
    lt = d.ts_gmt.dt.tz_localize("UTC").dt.tz_convert("America/Los_Angeles")
    mid = lt.dt.normalize()
    d["day_pt"] = mid.dt.tz_localize(None)
    d["slot"] = ((lt - mid).dt.total_seconds() // 3600).astype(int)      # 0..24, elapsed
    anchor = pd.Timestamp(f"{year - 1}-12-25")
    anchor -= pd.Timedelta(days=anchor.weekday())                        # a Monday
    d["week"] = ((d.day_pt - anchor).dt.days // 7).astype(int)
    d["week"] -= d.week.min()
    d["dow"] = d.day_pt.dt.day_of_week
    d["mcc_band"] = pd.cut(d.da_mcc, MCC_EDGES, labels=False, right=False)
    d["mcc_band"] = d.mcc_band.fillna(-1).astype(int)
    d = d.merge(top, on="ts_gmt", how="left")
    d["top_cnstr"] = d.top_cnstr.fillna("none")
    return d


# ------------------------------------------------------------------ observed statistic

def observed(d: pd.DataFrame) -> tuple[pd.DataFrame, float]:
    """BP2-02's per-location table (hit, day mean, day-clustered z against the pooled
    rate), recomputed by its own function; pnode is kept with node_id alongside."""
    sk = skill_by_location(d.assign(psc=TARGET), min_days=MIN_DAYS).droplevel("psc")
    pooled = float(d.hit.mean())
    nodes = d.groupby("pnode").node_id.first()
    sk = sk.join(nodes)
    b = d.dropna(subset=["hit", "hit_bench"]).groupby(["pnode", "day_pt"])[["hit", "hit_bench"]].mean()
    b["diff"] = b.hit - b.hit_bench
    g = b.groupby("pnode")
    sk["hit_bench_day_mean"] = g.hit_bench.mean()
    sk["z_vs_bench"] = g["diff"].mean() / (g["diff"].std() / np.sqrt(g.size()))
    return sk, pooled


# ------------------------------------------------------------------ 1. week-block placebo

def _cubes(g: pd.DataFrame, n_weeks: int):
    """(weeks, 7, 25) counts of up and down calls and outcomes at one location."""
    shape = (n_weeks, 7, 25)
    idx = (g.week.to_numpy(), g.dow.to_numpy(), g.slot.to_numpy())
    cubes = []
    for col, s in (("call", 1), ("call", -1), ("out", 1), ("out", -1)):
        a = np.zeros(shape)
        np.add.at(a, idx, (g[col].to_numpy() == s).astype(float))
        cubes.append(a)
    return cubes


def placebo(d: pd.DataFrame, tested: list, draws: int, seed: int = 1936):
    """Per tested location, the placebo distribution of the day-mean hit rate.

    H[w, w', dow] counts hits when week w's calls meet week w''s outcomes on the same
    day of week and hour; V counts the hours where both are non-zero. A draw maps each
    week w to perm[w]; a day enters when V > 0. Draw 0 is the identity (the observed
    statistic), which checks the decomposition against BP2-02's own number."""
    n_weeks = int(d.week.max()) + 1
    rng = np.random.default_rng(seed)
    perms = np.vstack([np.arange(n_weeks)] +
                      [rng.permutation(n_weeks) for _ in range(draws)])
    w = np.arange(n_weeks)[None, :]
    stats = {}
    by = d[d.pnode.isin(tested)].groupby("pnode")
    for k, (pn, g) in enumerate(by):
        cp, cm, op, om = _cubes(g, n_weeks)
        H = np.einsum("adh,bdh->abd", cp, op) + np.einsum("adh,bdh->abd", cm, om)
        V = np.einsum("adh,bdh->abd", cp + cm, op + om)
        h, v = H[w, perms], V[w, perms]                     # (draws+1, weeks, 7)
        with np.errstate(invalid="ignore", divide="ignore"):
            rate = np.where(v > 0, h / v, np.nan).reshape(len(perms), -1)
        n = np.sum(~np.isnan(rate), axis=1)
        mean = np.nanmean(rate, axis=1)
        sd = np.nanstd(rate, axis=1, ddof=1)
        stats[pn] = (mean, sd, n)
        if k % 200 == 0:
            print(f"    placebo {k}/{len(tested)}", flush=True)
    return stats


def placebo_table(sk: pd.DataFrame, stats: dict, pooled: float, zc: float):
    """z_pl, z_rel, the family-wise line, and the null count above BP2-02's line."""
    pn = list(stats)
    M = np.vstack([stats[p][0] for p in pn])                # (locations, draws+1)
    S = np.vstack([stats[p][1] for p in pn])
    N = np.vstack([stats[p][2] for p in pn])
    obs, null = M[:, 0], M[:, 1:]
    t = pd.DataFrame(index=pd.Index(pn, name="pnode"))
    t["obs_identity"] = obs
    # a draw can leave a thin location with no day where calls meet outcomes: NaN, skipped
    t["pl_mean"], t["pl_sd"] = np.nanmean(null, 1), np.nanstd(null, 1, ddof=1)
    t["pl_draws_used"] = np.sum(~np.isnan(null), 1)
    t["pl_p_upper"] = (1 + (null >= obs[:, None]).sum(1)) / (1 + null.shape[1])
    t["z_pl"] = (obs - t.pl_mean) / t.pl_sd
    days = sk.loc[pn, "days"].to_numpy()
    ok = np.isfinite(obs - t.pl_mean.to_numpy())
    typical = float(np.average((obs - t.pl_mean)[ok], weights=days[ok]))
    t["z_rel"] = (obs - t.pl_mean - typical) / t.pl_sd
    zstd = (null - t.pl_mean.to_numpy()[:, None]) / t.pl_sd.to_numpy()[:, None]
    fwer = float(np.quantile(np.nanmax(zstd, 0), 0.95))
    # BP2-02's own statistic under the null: (mean - pooled) / (sd / sqrt(days))
    with np.errstate(invalid="ignore", divide="ignore"):
        z_bp2_null = (null - pooled) / (S[:, 1:] / np.sqrt(N[:, 1:]))
    above = (z_bp2_null > zc).sum(0)
    summary = {
        "locations_tested": len(pn),
        "draws": int(null.shape[1]),
        "typical_excess_over_placebo": typical,
        "placebo_mean_pooled_dayweighted": float(np.average(t.pl_mean[ok], weights=days[ok])),
        "locations_with_nan_draws": int((t.pl_draws_used < null.shape[1]).sum()),
        "identity_check_max_abs_diff": float(np.nanmax(np.abs(obs - sk.loc[pn, "hit_day_mean"]))),
        "fwer_line_z_95": fwer,
        "bonferroni_line_z": zc,
        "null_count_above_bp2_line": {"mean": float(above.mean()),
                                      "p50": float(np.median(above)),
                                      "p95": float(np.quantile(above, 0.95)),
                                      "max": int(above.max())},
        "observed_count_above_bp2_line": int((sk.loc[pn, "z_hit"] > zc).sum()),
        "count_z_pl_above_fwer": int((t.z_pl > fwer).sum()),
        "count_z_rel_above_fwer": int((t.z_rel > fwer).sum()),
        "count_z_rel_below_minus_fwer": int((t.z_rel < -fwer).sum()),
    }
    zdf = pd.DataFrame(zstd, index=t.index)
    return t, summary, zdf


def group_test(t: pd.DataFrame, zdf: pd.DataFrame, nodes: list) -> dict:
    """Mean z_rel over a fixed set against the placebo distribution of the same mean.
    The placebo draws are standardised per location and centred at zero, so z_rel's
    'typical' shift has no analogue under the null; the comparison is one-sided."""
    nodes = [n for n in nodes if n in t.index]
    g = float(t.loc[nodes, "z_rel"].mean())
    null = zdf.loc[nodes].mean(0).to_numpy()
    null = null[np.isfinite(null)]
    return {"locations": len(nodes), "mean_z_rel": g,
            "null_p95": float(np.quantile(null, 0.95)),
            "null_sd": float(null.std(ddof=1)),
            "p_upper": float((1 + (null >= g).sum()) / (1 + len(null))),
            "count_z_rel_positive": int((t.loc[nodes, "z_rel"] > 0).sum())}


# ------------------------------------------------------------------ 3. regime control

def regime_z(d: pd.DataFrame, keys: list) -> pd.DataFrame:
    """Day-clustered z of (hit - p_s), p_s the independence hit rate within stratum s."""
    v = d.dropna(subset=["hit"]).copy()
    v["cp"], v["cm"] = (v.call > 0).astype(float), (v.call < 0).astype(float)
    v["op"], v["om"] = (v.out > 0).astype(float), (v.out < 0).astype(float)
    s = v.groupby(["pnode", *keys])[["cp", "cm", "op", "om"]].transform("sum")
    n = s.cp + s.cm
    v["excess"] = v.hit - (s.cp * s.op + s.cm * s.om) / n ** 2
    v["single"] = n == 1
    day = v.groupby(["pnode", "day_pt"]).excess.mean()
    g = day.groupby("pnode")
    out = pd.DataFrame({"excess": g.mean(), "sd": g.std(), "days": g.size()})
    out["z"] = out.excess / (out.sd / np.sqrt(out.days))
    out["share_hours_single_stratum"] = v.groupby("pnode").single.mean()
    return out


def regimes(d: pd.DataFrame, tested: list) -> pd.DataFrame:
    d = d[d.pnode.isin(tested)]
    cols = {}
    for name, keys in (("R0", []), ("R1", ["mcc_band"]), ("R2", ["mcc_band", "top_cnstr"])):
        r = regime_z(d, keys)
        typical = float(np.average(r.excess, weights=r.days))
        cols[f"{name}_excess"] = r.excess
        cols[f"{name}_z"] = r.z
        cols[f"{name}_z_rel"] = (r.excess - typical) / (r.sd / np.sqrt(r.days))
        cols[f"{name}_typical"] = pd.Series(typical, index=r.index)
        if name == "R2":
            cols["R2_share_single"] = r.share_hours_single_stratum
    return pd.DataFrame(cols)


# ------------------------------------------------------------------ driver

def run_year(con, year: int, draws: int, focus_nodes: list | None) -> dict:
    raw = frame_2025(con) if year == 2025 else frame_2024(con)
    d = prepare(raw, year, top_constraint(con, year))
    sk, pooled = observed(d)
    tested = sk.index[sk.days >= MIN_DAYS].tolist()
    zc = bonferroni_z(len(tested))
    print(f"  {year}: {len(d):,} location-hours, {len(tested)} tested, pooled {pooled:.4f}",
          flush=True)
    stats = placebo(d, tested, draws)
    pt, summ, zdf = placebo_table(sk, stats, pooled, zc)
    rg = regimes(d, tested)
    tab = sk.join(pt).join(rg)
    tab.to_parquet(OUT / f"location_tests_{year}.parquet")
    summ.update({"year": year, "location_hours": int(len(d)), "pooled_hit": pooled,
                 "hit_bench_pooled": float(d.hit_bench.mean()),
                 "da_mcc_missing_share": float(d.da_mcc.isna().mean()),
                 "rt_intervals_under_4_share": (float((d.rt_n < 4).mean())
                                                if "rt_n" in d else None),
                 "regime_typical": {k: float(rg[f"{k}_typical"].iloc[0])
                                    for k in ("R0", "R1", "R2")}})
    return {"table": tab, "summary": summ, "zstd": zdf}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--draws", type=int, default=2000)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    con = connect(threads=4, memory="4GB")

    r25 = run_year(con, 2025, args.draws, None)
    t25 = r25["table"]
    fwer = r25["summary"]["fwer_line_z_95"]
    survive = t25.index[t25.z_rel > fwer].tolist()
    focus = t25.loc[list(BP2_02_21)].assign(bp2_02=True)

    r24 = run_year(con, 2024, args.draws, None)
    t24 = r24["table"].reset_index().set_index("node_id")
    # the 21, followed by real node into 2024; a node may carry two 2024 pseudo-ids
    rep = []
    for pn, row in focus.iterrows():
        rep.append({"pnode_2025": pn, "node_id": row.node_id,
                    **({f"y24_{c}": t24.loc[[row.node_id]][c].iloc[0]
                        for c in ("pnode", "hours", "days", "hit", "hit_day_mean", "z_hit",
                                  "pl_mean", "pl_sd", "z_pl", "z_rel", "R1_z_rel",
                                  "R2_z_rel", "hit_bench_day_mean")}
                       if row.node_id in t24.index else {})})
    rep = pd.DataFrame(rep).set_index("pnode_2025")
    focus = focus.join(rep.drop(columns="node_id"))
    k = len(BP2_02_21)
    z21 = bonferroni_z(k, alpha=0.10)          # two-sided at 0.10 = one-sided 0.05 / 21
    focus["replicates_2024"] = focus.y24_z_rel > z21
    focus.to_parquet(OUT / "focus_21.parquet")
    y24_set = [int(p) for p in focus.y24_pnode.dropna()]
    groups = {"y2025_in_sample": group_test(t25, r25["zstd"], list(BP2_02_21)),
              "y2024_out_of_sample": group_test(r24["table"], r24["zstd"], y24_set)}

    summary = {
        "issue": "caisopeia #1936",
        "y2025": r25["summary"], "y2024": r24["summary"],
        "y2026": "no 2026 convergence bids on disk (virtualbidding data/derived, "
                 "caisopeia data/processed, 2026-12-10)",
        "survivors_2025_z_rel_above_fwer": [int(p) for p in survive],
        "focus_21_line_2024_one_sided": z21,
        "focus_21_found_2024": int(focus.y24_hours.notna().sum()),
        "focus_21_replicate_2024": [int(p) for p in focus.index[focus.replicates_2024]],
        "focus_set_group_test": groups,
    }
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2, default=float) + "\n")
    cols = ["node_id", "days", "hit_day_mean", "z_hit", "pl_mean", "pl_sd", "z_pl", "z_rel",
            "R1_z_rel", "R2_z_rel", "hit_bench_day_mean", "z_vs_bench",
            "y24_days", "y24_hit_day_mean", "y24_pl_mean", "y24_z_pl", "y24_z_rel",
            "y24_R1_z_rel"]
    with pd.option_context("display.width", 250, "display.max_columns", 40):
        print(focus[cols].round(3).to_string())
    print(json.dumps(summary, indent=2, default=float))


if __name__ == "__main__":
    main()
