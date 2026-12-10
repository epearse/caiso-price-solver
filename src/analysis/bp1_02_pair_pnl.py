"""BP1-02 (caisopeia #1879): profit and loss of each balanced participant's location
pairs, leg by leg, by month, 2025.

Rule fixed before the run (2026-12-10, alt03 session):

Universe. The 42 participants whose 2025 offsetting share is above 90 % on cleared MW at
each location's own price (BP1-05, `bp1_05_participants.parquet`, year 2025, basis loc).

Pairs. Rebuilt hour by hour from BP-03's location-price clearing
(`nodal_clearing_2025.parquet`, clr_supply_mw / clr_demand_mw), with BP-09's convention:
within one participant and hour, supply and demand at the same location cancel first (a
self pair, whose P&L is zero by construction). What remains is net sell legs s_a and net
buy legs b_b; the matched volume M = min(sum s, sum b) is shared out in proportion,
    v(a, b, h) = M * s_a / sum s * b_b / sum b.
BP1-01's book was built on the system-price clearing estimate (BP-09); BP-04's P&L is
on the location-price clearing (BP-03), so the pairs are rebuilt here on BP-03 to price
them consistently. Pair identities can therefore differ from BP1-01's at the margin.

Leg P&L, per hour, with BP-01's spread = DA - RT (CAISO tariff 11.3, as BP-04):
    supply leg  =  v * spread_lmp(a)       demand leg  = -v * spread_lmp(b)
    pair        =  v * (spread_lmp(a) - spread_lmp(b))
The energy component is the same at every location in an hour, so it cancels inside a
pair: a pair's P&L is its congestion and loss difference only. Both are reported.
A leg at a location without a name (no BP-01 price) leaves the pair unpriced in that hour:
its P&L is unknown, not zero, and `priced_mwh` says how much of the pair was priced.

Months are Pacific. A pair is active in a month with any allocated MWh, and priced in a
month when at least 95 % of that month's MWh was priced.

Major pair. A pair in its participant's core, i.e. among the pairs (by annual allocated
MWh, descending) that reach 50 % of the participant's matched volume, or any pair with
at least 1 % of it. Only major pairs are flagged and ranked; every pair is written.

Flags and ranking (major pairs with at least 3 priced months; others are `thin`):
    loses_most_months   pair P&L < 0 in more than half of its priced months
    gains_most_months   pair P&L > 0 in more than half of its priced months
    loss persistence    months_neg / months_priced, then annual P&L ascending
    gain persistence    months_pos / months_priced, then annual P&L descending
    leg split           `subsidised` when one leg loses for the year while the pair as
                        a whole gains: the other leg pays for it. This is the shape BP-04
                        called "a position paid for elsewhere"; it is a screen, not a
                        finding, and being outside it clears nothing.

Outputs (data/derived/bp1/, gitignored):
  bp1_02_pair_month_2025.parquet     psc x sell x buy x month: MWh, legs, components
  bp1_02_pairs_2025.parquet          psc x sell x buy: annual, months, flags, ranks
  bp1_02_participants_2025.parquet   psc: matched volume reconciliation, flag counts
  bp1_02_summary_2025.json

Locations stay masked numbers (BP-07): the outputs carry the masked pnode and, for the
named hubs and load points only, their name in the prose. No participant is named.
Nothing is `cleared`.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DERIVED = ROOT / "data" / "derived"
CLEARING = DERIVED / "nodal_clearing_2025.parquet"
SPREAD = DERIVED / "da_rt_spread_2025"
BP1_05 = DERIVED / "bp1" / "bp1_05_participants.parquet"
BP4 = DERIVED / "bp4_pnl"
OUT = DERIVED / "bp1"

BALANCED = 0.9
EPS = 1e-9
CORE = 0.5
MAJOR_MIN_SHARE = 0.01
MIN_MONTHS = 3
PRICED_MONTH = 0.95
MONTHS = [f"2025-{m:02d}" for m in range(1, 13)]
PT_MONTH = "strftime(timezone('America/Los_Angeles', timezone('UTC', ts_gmt)), '%Y-%m')"


# ---------------------------------------------------------------- pure rules

def allocate(sell: np.ndarray, buy: np.ndarray) -> np.ndarray:
    """One participant-hour: net sell legs and net buy legs (both >= 0) -> v[a, b]."""
    S, B = sell.sum(), buy.sum()
    if S <= EPS or B <= EPS:
        return np.zeros((len(sell), len(buy)))
    return min(S, B) * np.outer(sell / S, buy / B)


def leg_pnl(v: float, spread_sell: float, spread_buy: float) -> tuple[float, float]:
    """(supply leg, demand leg) for v MWh sold at the sell location and bought at the buy."""
    return v * spread_sell, -v * spread_buy


def major_mask(mwh: pd.Series, core: float = CORE, min_share: float = MAJOR_MIN_SHARE) -> pd.Series:
    """Within one participant's pairs: core (reaching `core` of volume) or >= min_share."""
    order = mwh.sort_values(ascending=False, kind="mergesort")
    share = order / order.sum()
    before = share.cumsum() - share
    m = (before < core) | (share >= min_share)
    return m.reindex(mwh.index)


def flags(pnl_by_month: pd.Series) -> dict:
    """pnl_by_month: the pair's P&L in its priced months."""
    n = int(pnl_by_month.size)
    neg, pos = int((pnl_by_month < 0).sum()), int((pnl_by_month > 0).sum())
    return {"months_priced": n, "months_neg": neg, "months_pos": pos,
            "loses_most_months": n > 0 and neg > n / 2,
            "gains_most_months": n > 0 and pos > n / 2}


def leg_split(sup: float, dem: float) -> str:
    pair = sup + dem
    if pair > 0 and (sup < 0 or dem < 0):
        return "subsidised"
    if pair < 0 and (sup > 0 or dem > 0):
        return "losing pair, one leg gains"
    if pair < 0:
        return "both legs lose"
    return "both legs gain" if pair > 0 else "flat"


# ---------------------------------------------------------------- build

def build(con) -> pd.DataFrame:
    con.sql(f"""create table bal as select psc from '{BP1_05}'
                where year = 2025 and basis = 'loc' and off_share > {BALANCED}""")
    con.sql(f"""create table legs as
        select c.psc, c.ts_gmt, c.pnode, any_value(c.node) node,
               {PT_MONTH.replace('ts_gmt', 'c.ts_gmt')} as month,
               sum(c.clr_supply_mw) s, sum(c.clr_demand_mw) d,
               sum(c.clr_supply_mw) - sum(c.clr_demand_mw) net,
               least(sum(c.clr_supply_mw), sum(c.clr_demand_mw)) self_mwh
        from '{CLEARING}' c join bal using (psc)
        where c.clr_supply_mw > 0 or c.clr_demand_mw > 0
        group by c.psc, c.ts_gmt, c.pnode""")
    con.sql("""create table ph as
        select psc, ts_gmt, any_value(month) as month,
               sum(greatest(net, 0)) S, sum(greatest(-net, 0)) B,
               least(sum(greatest(net, 0)), sum(greatest(-net, 0))) M,
               sum(self_mwh) self_mwh, sum(s) gross_s, sum(d) gross_d
        from legs group by psc, ts_gmt""")
    con.sql(f"""create table sp as select ts_gmt, node, spread_lmp, spread_mcc, spread_mcl
                from '{SPREAD}/*.parquet'""")
    parts = []
    for m in MONTHS:
        t = time.time()
        df = con.sql(f"""
            with sl as (select l.psc, l.ts_gmt, l.pnode, l.node, l.net * h.M / h.S w
                        from legs l join ph h using (psc, ts_gmt)
                        where l.month = '{m}' and l.net > {EPS} and h.M > {EPS}),
                 bl as (select l.psc, l.ts_gmt, l.pnode, l.node, -l.net / h.B w
                        from legs l join ph h using (psc, ts_gmt)
                        where l.month = '{m}' and l.net < -{EPS} and h.M > {EPS}),
                 pr as (select sl.psc, sl.ts_gmt, sl.pnode sell_node, bl.pnode buy_node,
                               sl.node sell_name, bl.node buy_name, sl.w * bl.w v
                        from sl join bl using (psc, ts_gmt))
            select pr.psc, pr.sell_node, pr.buy_node, '{m}' as month,
                   any_value(pr.sell_name) sell_name, any_value(pr.buy_name) buy_name,
                   sum(v) mwh, count(*) as hours,
                   sum(case when a.spread_lmp is not null and b.spread_lmp is not null
                            then v else 0 end) priced_mwh,
                   sum(v * a.spread_lmp) filter (where b.spread_lmp is not null) sup_lmp,
                   sum(-v * b.spread_lmp) filter (where a.spread_lmp is not null) dem_lmp,
                   sum(v * (a.spread_mcc - b.spread_mcc)) pair_mcc,
                   sum(v * (a.spread_mcl - b.spread_mcl)) pair_mcl
            from pr
            left join sp a on a.node = pr.sell_name and a.ts_gmt = pr.ts_gmt
            left join sp b on b.node = pr.buy_name and b.ts_gmt = pr.ts_gmt
            group by pr.psc, pr.sell_node, pr.buy_node""").df()
        parts.append(df)
        print(f"  {m}: {len(df):,} pair rows, {time.time() - t:.0f} s", flush=True)
    pm = pd.concat(parts, ignore_index=True)
    pm["pair_lmp"] = pm.sup_lmp + pm.dem_lmp
    return pm


def pair_table(pm: pd.DataFrame) -> pd.DataFrame:
    pm = pm.assign(priced_month=pm.priced_mwh >= PRICED_MONTH * pm.mwh)
    key = ["psc", "sell_node", "buy_node"]
    g = pm.groupby(key, sort=False)
    pairs = g.agg(sell_name=("sell_name", "first"), buy_name=("buy_name", "first"),
                  mwh=("mwh", "sum"), priced_mwh=("priced_mwh", "sum"), hours=("hours", "sum"),
                  months_active=("month", "nunique"),
                  sup_lmp=("sup_lmp", "sum"), dem_lmp=("dem_lmp", "sum"),
                  pair_lmp=("pair_lmp", "sum"), pair_mcc=("pair_mcc", "sum"),
                  pair_mcl=("pair_mcl", "sum")).reset_index()
    pairs["share"] = pairs.mwh / pairs.groupby("psc").mwh.transform("sum")
    pairs["major"] = pairs.groupby("psc", group_keys=False).mwh.apply(major_mask).astype(bool)
    pairs["mw_when_held"] = pairs.mwh / pairs.hours
    pr = pm[pm.priced_month]
    f = pd.DataFrame([{**dict(zip(key, k)), **flags(s.pair_lmp)}
                      for k, s in pr.groupby(key, sort=False)])
    pairs = pairs.merge(f, on=key, how="left")
    for c in ("months_priced", "months_neg", "months_pos"):
        pairs[c] = pairs[c].fillna(0).astype(int)
    for c in ("loses_most_months", "gains_most_months"):
        pairs[c] = pairs[c].fillna(False).astype(bool)
    pairs["leg_split"] = [leg_split(a, b) for a, b in zip(pairs.sup_lmp, pairs.dem_lmp)]
    pairs["rankable"] = pairs.major & (pairs.months_priced >= MIN_MONTHS)
    pairs["loss_persistence"] = pairs.months_neg / pairs.months_priced.replace(0, np.nan)
    pairs["gain_persistence"] = pairs.months_pos / pairs.months_priced.replace(0, np.nan)
    r = pairs[pairs.rankable]
    lo = r.sort_values(["loss_persistence", "pair_lmp"], ascending=[False, True])
    hi = r.sort_values(["gain_persistence", "pair_lmp"], ascending=[False, False])
    pairs["loss_rank"] = pd.Series(np.arange(1, len(lo) + 1), index=lo.index)
    pairs["gain_rank"] = pd.Series(np.arange(1, len(hi) + 1), index=hi.index)
    return pairs.sort_values(["psc", "mwh"], ascending=[True, False]).reset_index(drop=True)


def participant_table(con, pairs: pd.DataFrame) -> pd.DataFrame:
    ph = con.sql("""select psc, sum(M) matched_mwh, sum(self_mwh) self_mwh,
                           sum(gross_s) + sum(gross_d) gross_mwh
                    from ph group by psc""").df()
    b5 = pd.read_parquet(BP1_05).query("year == 2025 and basis == 'loc'")[["psc", "off", "gross", "off_share"]]
    pp = ph.merge(b5, on="psc", how="left")
    # identity: offsetting volume (both sides) = 2 * (self + matched cross volume)
    pp["off_rebuilt"] = 2 * (pp.self_mwh + pp.matched_mwh)
    pp["off_rel_err"] = (pp.off_rebuilt - pp["off"]) / pp["off"]
    a = pairs.groupby("psc").agg(
        pairs=("mwh", "size"), pair_mwh=("mwh", "sum"), priced_mwh=("priced_mwh", "sum"),
        major_pairs=("major", "sum"), rankable_pairs=("rankable", "sum"),
        pair_lmp=("pair_lmp", "sum"), sup_lmp=("sup_lmp", "sum"), dem_lmp=("dem_lmp", "sum"))
    r = pairs[pairs.rankable]
    a = a.join(r.groupby("psc").agg(
        major_losing=("loses_most_months", "sum"), major_gaining=("gains_most_months", "sum"),
        major_subsidised=("leg_split", lambda s: int((s == "subsidised").sum()))))
    pnl = pd.read_parquet(BP4 / "pnl_participants_2025.parquet")[["psc", "pnl_lmp", "tail_flag"]]
    pp = pp.merge(a.reset_index(), on="psc", how="left").merge(
        pnl.rename(columns={"pnl_lmp": "bp04_pnl_lmp", "tail_flag": "bp04_tail"}), on="psc", how="left")
    pp["priced_share"] = pp.priced_mwh / pp.pair_mwh
    return pp.sort_values("off_share", ascending=False).reset_index(drop=True)


def bp04_loss_legs(pairs: pd.DataFrame) -> pd.DataFrame:
    """BP-04's location-level sustained losses inside the balanced books: which pairs carry
    that location as a leg, and does the pair's other leg pay for it."""
    tails = pd.read_parquet(BP4 / "pnl_location_tails_2025.parquet")
    lt = tails[(tails.tail_flag == "sustained loss") & tails.psc.isin(pairs.psc.unique())]
    rows = []
    for t in lt.itertuples():
        p = pairs[(pairs.psc == t.psc) & ((pairs.sell_node == t.pnode) | (pairs.buy_node == t.pnode))]
        if p.empty:
            rows.append({"psc": t.psc, "pnode": t.pnode, "loc_pnl_lmp": t.pnl_lmp,
                         "loc_clr_mwh": t.clr_mwh, "in_pairs_mwh": 0.0})
            continue
        side = np.where(p.sell_node == t.pnode, p.sup_lmp, p.dem_lmp)
        other = np.where(p.sell_node == t.pnode, p.dem_lmp, p.sup_lmp)
        rows.append({"psc": t.psc, "pnode": t.pnode, "loc_pnl_lmp": t.pnl_lmp,
                     "loc_clr_mwh": t.clr_mwh, "in_pairs_mwh": float(p.mwh.sum()),
                     "leg_pnl_in_pairs": float(np.nansum(side)),
                     "other_legs_pnl": float(np.nansum(other)),
                     "pairs_pnl": float(p.pair_lmp.sum())})
    out = pd.DataFrame(rows)
    out["paid_by_other_leg"] = (out.leg_pnl_in_pairs < 0) & (out.pairs_pnl > 0)
    return out


def main() -> None:
    t0 = time.time()
    OUT.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.sql("set threads=4; set memory_limit='8GB'; set preserve_insertion_order=false")
    pm = build(con)
    pairs = pair_table(pm)
    pp = participant_table(con, pairs)
    loss_legs = bp04_loss_legs(pairs)
    pm.to_parquet(OUT / "bp1_02_pair_month_2025.parquet", index=False)
    pairs.to_parquet(OUT / "bp1_02_pairs_2025.parquet", index=False)
    pp.to_parquet(OUT / "bp1_02_participants_2025.parquet", index=False)
    loss_legs.to_parquet(OUT / "bp1_02_bp04_loss_legs_2025.parquet", index=False)

    r = pairs[pairs.rankable]
    summ = {
        "rule": {"balanced": BALANCED, "core": CORE, "major_min_share": MAJOR_MIN_SHARE,
                 "min_priced_months": MIN_MONTHS, "priced_month": PRICED_MONTH},
        "participants": int(pp.psc.nunique()),
        "pairs": int(len(pairs)), "pair_mwh": float(pairs.mwh.sum()),
        "priced_share": float(pairs.priced_mwh.sum() / pairs.mwh.sum()),
        "off_rel_err_max_abs": float(pp.off_rel_err.abs().max()),
        "major_pairs": int(pairs.major.sum()), "rankable_pairs": int(len(r)),
        "rankable_mwh_share": float(r.mwh.sum() / pairs.mwh.sum()),
        "rankable_losing": int(r.loses_most_months.sum()),
        "rankable_gaining": int(r.gains_most_months.sum()),
        "leg_split_rankable": r.leg_split.value_counts().to_dict(),
        "pair_lmp_total": float(pairs.pair_lmp.sum()),
        "pair_mcc_total": float(pairs.pair_mcc.sum()),
        "pair_mcl_total": float(pairs.pair_mcl.sum()),
        "bp04_loss_legs": int(len(loss_legs)),
        "bp04_loss_legs_paid_by_other_leg": int(loss_legs.paid_by_other_leg.sum()),
        "runtime_s": round(time.time() - t0, 1),
    }
    (OUT / "bp1_02_summary_2025.json").write_text(json.dumps(summ, indent=1, default=str) + "\n")
    print(json.dumps(summ, indent=1, default=str))


if __name__ == "__main__":
    main()
