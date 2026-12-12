"""caisopeia #1984 (BP1-02 follow-up): do the balanced books' losing pairs pay for
themselves in uplift avoided?

Rule fixed before the run (2026-12-12, alt02 session).

Population (from BP1-02's `bp1_02_pairs_2025.parquet`, no re-ranking):
  * the 5 pairs BP1-02's table flags: major, >= 3 priced months, share >= 5 %, loses
    in most priced months;
  * every major, rankable (>= 3 priced months) pair that loses in most months in the
    books of 622161 and 188821, the two books the issue names.

Positions. Each target book is rebuilt hour by hour on BP-03's location-price clearing
(`nodal_clearing_2025.parquet`), exactly as BP1-02 builds pairs: same-location supply
and demand cancel first, then the matched volume M = min(S, B) of net legs is shared in
proportion, v(a, b, h) = M * s_a / S * b_b / B (BP-09's convention). `v_min` =
min(s_a, b_b), BP-09's `mwh_min`, is the allocation-free upper bound on the same pair.

The charge (BP-08, caisopeia `src/bp08_bcr_offsetting.py`, tariff 11.8.6.5.3.1).
Per hour, the RUC virtual-supply obligation of a Scheduling Coordinator with net supply
x = max(0, S - D) is x * N / P, P = sum over SCs of max(0, S - D), N = max(0, system
sum (S - D)). Everyone else's P and net come from BP-08's own system-price positions,
rebuilt here with BP-08's SQL and reconciled to its hourly table. The target book
enters at its location-price position, the basis its pairs are priced on. Dollars are
obligation x rate, at BP-08's flat $1.92 and the published-net calibration $2.39.

Counterfactuals, one pair at a time, every other book fixed:
  * pair removed: S - v and D - v. The book's net S - D does not move, so neither does
    the obligation. This is an identity under any pairing convention; it is computed,
    not assumed, and the largest |difference| is reported.
  * demand leg removed: D - v. The book's supply at the pair's sell location is left
    un-netted. Pot fixed (N held, BP-08's headline) and leg-removed (N rises by the
    net change, BP-08's sensitivity).
  * supply leg removed: S - v. It can only lower the obligation.
"Charge a leg cancels" = obligation with that leg removed - actual, times the rate.

Statements, per pair:
  * pair:         loss vs charge the pair cancels (always 0)
  * demand leg:   the leg's P&L plus the charge it cancels. If >= 0, the demand leg pays
                  for itself as the hedge of its supply leg's charge: holding the pair
                  beats holding the supply leg alone. It does not make the pair beat
                  holding neither leg, which only the pair's own P&L decides.
Hour level: the share of the hours a pair is held in which the book would be net long
(net > 1e-6 MW) without the pair, and without its demand leg.

Locations: hubs (TH_) and load aggregation points (DLAP_) by name; every other location
a masked number (BP-07). Participants are the feed's pseudonyms. A pair that pays for
itself is explained as to mechanism, not intent; nothing is `cleared`.

Run: .venv/bin/python src/analysis/bp1984_losing_pair_charge.py
"""
from __future__ import annotations

import hashlib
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
VIRTUALS = DERIVED / "virtuals_hourly.parquet"
MCE = DERIVED / "mce_hourly.parquet"
PAIRS = DERIVED / "bp1" / "bp1_02_pairs_2025.parquet"
CAISOPEIA = Path.home() / "source" / "energy" / "caisopeia"
BP08_HOURLY = CAISOPEIA / "data" / "processed" / "bp08_bcr_offset_2025_hourly.parquet"
BP08_PP = CAISOPEIA / "data" / "processed" / "bp08_bcr_offset_2025.parquet"
BP08_SUMMARY = CAISOPEIA / "data" / "processed" / "bp08_bcr_offset_2025_summary.json"
OUT = DERIVED / "bp1"

NAMED_BOOKS = (622161, 188821)
SHARE_MIN = 0.05
MIN_MONTHS = 3
EPS = 1e-9
NET_LONG = 1e-6
PT_MONTH = "strftime(timezone('America/Los_Angeles', timezone('UTC', ts_gmt)), '%Y-%m')"


# ---------------------------------------------------------------- pure rules

def obligation(net: np.ndarray, p_others: np.ndarray, n_sys: np.ndarray) -> np.ndarray:
    """RUC tier-1 obligation of one SC: x * N / (P_others + x), x = max(0, net)."""
    x = np.clip(net, 0, None)
    den = p_others + x
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(den > 0, x * n_sys / den, 0.0)


def counterfactuals(S, D, raw_others, p_others, v) -> dict:
    """Obligations, actual and with the pair / one leg of it removed, for one book.

    S, D: the book's supply and demand (net legs); raw_others: everyone else's sum(S - D); p_others: everyone
    else's sum max(0, S - D); v: the pair's MWh in each hour.
    """
    net = S - D
    n0 = np.clip(raw_others + net, 0, None)
    out = {"actual": obligation(net, p_others, n0),
           "pair": obligation((S - v) - (D - v), p_others, n0)}
    for leg, new in (("dem", net + v), ("sup", net - v)):
        out[f"{leg}_pot"] = obligation(new, p_others, n0)
        out[f"{leg}_lr"] = obligation(new, p_others, np.clip(raw_others + new, 0, None))
    return out


def label(name: str | None, pnode: int) -> str:
    """BP-07: hubs and load points by name, every other location a masked number."""
    if isinstance(name, str) and (name.startswith("TH_") or name.startswith("DLAP_")):
        return name.removesuffix("-APND")
    return str(pnode)


def statement(loss_side: float, cancelled: float) -> str:
    """loss_side: a P&L (negative = loss). Which is larger, the loss or the charge?"""
    if loss_side >= 0:
        return "no loss"
    return "charge cancelled exceeds loss" if cancelled > -loss_side else "loss exceeds charge cancelled"


# ---------------------------------------------------------------- build

def targets(con) -> pd.DataFrame:
    books = ",".join(map(str, NAMED_BOOKS))
    return con.sql(f"""
        select psc, sell_node, buy_node, sell_name, buy_name, share, mwh, hours,
               months_neg, months_priced, pair_lmp, sup_lmp, dem_lmp, pair_mcc,
               (share >= {SHARE_MIN}) as bp1_02_table
        from '{PAIRS}'
        where major and months_priced >= {MIN_MONTHS} and loses_most_months
          and (share >= {SHARE_MIN} or psc in ({books}))
        order by psc, pair_lmp""").df()


def system_others(con) -> pd.DataFrame:
    """BP-08's participant-hour positions (its SQL), reduced to system P and raw net."""
    con.sql(f"""create table ph08 as
        select v.psc, v.ts_gmt,
               sum(case when side='supply' and price<=m.mce then mw else 0 end) s,
               sum(case when side='demand' and price>=m.mce then mw else 0 end) d
        from '{VIRTUALS}' v join '{MCE}' m using (ts_gmt) group by all""")
    return con.sql("""select ts_gmt, sum(greatest(s - d, 0)) P, sum(s - d) raw
                      from ph08 group by ts_gmt order by ts_gmt""").df()


def book_hours(con, books: list[int]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Location-price legs and per-hour totals of the target books."""
    b = ",".join(map(str, books))
    con.sql(f"""create table legs as
        select psc, ts_gmt, pnode, any_value(node) node,
               sum(clr_supply_mw) - sum(clr_demand_mw) net
        from '{CLEARING}' where psc in ({b}) and (clr_supply_mw > 0 or clr_demand_mw > 0)
        group by psc, ts_gmt, pnode""")
    hrs = con.sql("""select psc, ts_gmt, sum(net) net, sum(greatest(net, 0)) S,
                            sum(greatest(-net, 0)) B from legs group by psc, ts_gmt""").df()
    ph = con.sql("select psc, ts_gmt, pnode, node, net from legs").df()
    return hrs, ph


def pair_hours(legs: pd.DataFrame, hrs: pd.DataFrame, t: pd.Series,
               spread: pd.DataFrame) -> pd.DataFrame:
    """Hourly v, v_min and leg P&L of one pair, on every hour of its book."""
    lb = legs[legs.psc == t.psc]
    a = lb[(lb.pnode == t.sell_node) & (lb.net > EPS)][["ts_gmt", "net", "node"]]
    b = lb[(lb.pnode == t.buy_node) & (lb.net < -EPS)][["ts_gmt", "net", "node"]]
    h = hrs[hrs.psc == t.psc].merge(a.rename(columns={"net": "s_a", "node": "na"}),
                                    on="ts_gmt", how="left")
    h = h.merge(b.rename(columns={"net": "b_b", "node": "nb"}), on="ts_gmt", how="left")
    h["s_a"] = h.s_a.fillna(0.0)
    h["b_b"] = -h.b_b.fillna(0.0)
    M = np.minimum(h.S, h.B)
    with np.errstate(divide="ignore", invalid="ignore"):
        h["v"] = np.where((h.S > EPS) & (h.B > EPS), M * h.s_a / h.S * h.b_b / h.B, 0.0)
    h["v_min"] = np.minimum(h.s_a, h.b_b)
    sa = spread.rename(columns={"node": "na", "spread_lmp": "sp_a"})
    sb = spread.rename(columns={"node": "nb", "spread_lmp": "sp_b"})
    h = h.merge(sa, on=["ts_gmt", "na"], how="left").merge(sb, on=["ts_gmt", "nb"], how="left")
    return h


def evaluate(h: pd.DataFrame, sysx: pd.DataFrame, own08: pd.DataFrame, vcol: str) -> dict:
    """Obligation counterfactuals for one pair at volume column `vcol`."""
    h = h.merge(sysx, on="ts_gmt", how="left").merge(own08, on="ts_gmt", how="left")
    h[["s08", "d08"]] = h[["s08", "d08"]].fillna(0.0)
    p_oth = (h.P - (h.s08 - h.d08).clip(lower=0)).to_numpy()
    raw_oth = (h.raw - (h.s08 - h.d08)).to_numpy()
    v = h[vcol].to_numpy()
    S, D = h.S.to_numpy(), h.B.to_numpy()
    cf = counterfactuals(S, D, raw_oth, p_oth, v)
    held = v > EPS
    priced = held & h.sp_a.notna().to_numpy() & h.sp_b.notna().to_numpy()
    sup = np.where(priced, v * h.sp_a.fillna(0), 0.0)
    dem = np.where(priced, -v * h.sp_b.fillna(0), 0.0)
    a = cf["actual"]
    return {
        "mwh": float(v.sum()), "hours_held": int(held.sum()),
        "priced_mwh": float(v[priced].sum()),
        "pair_pnl": float(sup.sum() + dem.sum()), "sup_pnl": float(sup.sum()),
        "dem_pnl": float(dem.sum()),
        "obl_actual": float(a.sum()),
        "obl_pair_removed_max_abs_diff": float(np.abs(cf["pair"] - a).max()),
        "obl_cancel_pair": float((cf["pair"] - a).sum()),
        "obl_cancel_dem_pot": float((cf["dem_pot"] - a).sum()),
        "obl_cancel_dem_lr": float((cf["dem_lr"] - a).sum()),
        "obl_cancel_sup_pot": float((cf["sup_pot"] - a).sum()),
        "obl_cancel_sup_lr": float((cf["sup_lr"] - a).sum()),
        "hours_net_long_actual": int((held & (S - D > NET_LONG)).sum()),
        "hours_net_long_without_pair": int((held & ((S - v) - (D - v) > NET_LONG)).sum()),
        "hours_net_long_without_dem": int((held & (S - D + v > NET_LONG)).sum()),
    }


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()


def main() -> int:
    t0 = time.time()
    con = duckdb.connect()
    con.sql("set memory_limit='4GB'; set threads=4")
    tg = targets(con)
    books = sorted(tg.psc.unique().tolist())
    print(f"{len(tg)} pairs in {len(books)} books", flush=True)

    bp08 = json.loads(BP08_SUMMARY.read_text())
    rates = {"flat": bp08["rate_usd_per_mwh_of_obligation"],
             "published": bp08["rate_if_published_net"]}

    sysx = system_others(con)
    ref = pd.read_parquet(BP08_HOURLY)
    chk = sysx.merge(ref, on="ts_gmt")
    rec = {"hours": int(len(chk)), "hours_bp08": int(len(ref)),
           "max_abs_P_diff": float((chk.P - chk.sys_pos_net_vs).abs().max()),
           "max_abs_N_diff": float((chk.raw.clip(lower=0) - chk.sys_net_vs).abs().max())}
    print("BP-08 reconciliation", rec, flush=True)
    b = ",".join(map(str, books))
    own08 = con.sql(f"select psc, ts_gmt, s s08, d d08 from ph08 where psc in ({b})").df()

    hrs, legs = book_hours(con, books)
    spread = con.sql(f"select ts_gmt, node, spread_lmp from '{SPREAD}/*.parquet'").df()

    # BP-08's own reading of each book, recomputed on the location basis for comparison
    pp08 = pd.read_parquet(BP08_PP).set_index("psc")
    books_out = []
    for p in books:
        hb = hrs[hrs.psc == p].merge(sysx, on="ts_gmt", how="left").merge(
            own08[own08.psc == p].drop(columns="psc"), on="ts_gmt", how="left")
        hb[["s08", "d08"]] = hb[["s08", "d08"]].fillna(0.0)
        po = hb.P - (hb.s08 - hb.d08).clip(lower=0)
        ro = hb.raw - (hb.s08 - hb.d08)
        a = obligation(hb.net.to_numpy(), po.to_numpy(),
                       np.clip((ro + hb.net).to_numpy(), 0, None))
        books_out.append({"psc": p, "hours": int(len(hb)),
                          "hours_net_long_loc": int((hb.net > NET_LONG).sum()),
                          "charge_loc_flat_usd": float(a.sum() * rates["flat"]),
                          "charge_bp08_usd": float(pp08.loc[p, "charge_usd"]) if p in pp08.index else None,
                          "avoided_bp08_usd": float(pp08.loc[p, "avoided_usd"]) if p in pp08.index else None})

    rows = []
    for _, t in tg.iterrows():
        h = pair_hours(legs, hrs, t, spread)
        own = own08[own08.psc == t.psc].drop(columns="psc")
        r = {"psc": int(t.psc), "sell": label(t.sell_name, t.sell_node),
             "buy": label(t.buy_name, t.buy_node), "sell_node": int(t.sell_node),
             "buy_node": int(t.buy_node), "bp1_02_table": bool(t.bp1_02_table),
             "share": float(t.share), "months_neg": int(t.months_neg),
             "months_priced": int(t.months_priced), "bp1_02_mwh": float(t.mwh),
             "bp1_02_pair_pnl": float(t.pair_lmp), "bp1_02_sup_pnl": float(t.sup_lmp),
             "bp1_02_dem_pnl": float(t.dem_lmp)}
        for vcol, tag in (("v", ""), ("v_min", "_mwhmin")):
            e = evaluate(h, sysx, own, vcol)
            for k, val in e.items():
                r[k + tag] = val
        for rn, rate in rates.items():
            for leg in ("pair", "dem_pot", "dem_lr", "sup_pot"):
                for tag in ("", "_mwhmin"):
                    r[f"usd_cancel_{leg}_{rn}{tag}"] = r[f"obl_cancel_{leg}{tag}"] * rate
        rows.append(r)
        print(f"  {t.psc} {r['sell']} -> {r['buy']}: pair {r['pair_pnl']:,.0f}, "
              f"dem leg {r['dem_pnl']:,.0f}, dem cancels {r['usd_cancel_dem_pot_flat']:,.0f} "
              f"(lr {r['usd_cancel_dem_lr_flat']:,.0f})", flush=True)

    res = pd.DataFrame(rows)
    for rn in rates:
        for leg in ("dem_pot", "dem_lr"):
            for tag in ("", "_mwhmin"):
                res[f"dem_{leg[4:]}_{rn}{tag}_statement"] = [
                    statement(d, c) for d, c in zip(res[f"dem_pnl{tag}"],
                                                    res[f"usd_cancel_{leg}_{rn}{tag}"])]
        res[f"pair_{rn}_statement"] = [statement(p, c) for p, c in
                                       zip(res.pair_pnl, res[f"usd_cancel_pair_{rn}"])]
    res.to_parquet(OUT / "bp1984_losing_pairs_2025.parquet", index=False)

    summary = {
        "issue": "caisopeia #1984", "rates_usd_per_mwh": rates,
        "bp08_reconciliation": rec, "books": books_out,
        "pairs": int(len(res)),
        "pairs_reconcile_bp1_02": {
            "max_abs_mwh_diff": float((res.mwh - res.bp1_02_mwh).abs().max()),
            "max_abs_pair_pnl_diff": float((res.pair_pnl - res.bp1_02_pair_pnl).abs().max())},
        "pair_removed_max_abs_obligation_diff": float(res.obl_pair_removed_max_abs_diff.max()),
        "inputs": {k: {"path": str(v), "sha256": _sha(v)} for k, v in {
            "nodal_clearing": CLEARING, "virtuals_hourly": VIRTUALS, "mce_hourly": MCE,
            "bp1_02_pairs": PAIRS, "bp08_hourly": BP08_HOURLY, "bp08_pp": BP08_PP}.items()},
        "seconds": round(time.time() - t0, 1),
    }
    (OUT / "bp1984_summary_2025.json").write_text(json.dumps(summary, indent=1) + "\n")
    print(json.dumps({k: v for k, v in summary.items() if k != "inputs"}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
