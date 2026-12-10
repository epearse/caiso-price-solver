"""Every location pair in the 2025 virtual book, ranked (BP-09, caisopeia #1878).

BP4 (sell at the PG&E load point, buy at the NP15 on-peak hub) was found by accident.
BP1 says three quarters of cleared virtual volume is offset by the same participant
in the same hour, almost never at the same location, so the volume sits in pairs of
locations. This finds all of them.

Definitions, per participant and UTC hour (the inputs are bidder_patterns.py's
participant x node x hour positions, `s` supply MW and `d` demand MW at each node):

  same-node offset   x_n = min(s_n, d_n)         the node's self pair (n, n)
  net legs           S_n = s_n - x_n,  D_n = d_n - x_n
  hour totals        S = sum S_n,  D = sum D_n,  M = min(S, D)
  cross pair volume  v(a, b) = S_a * D_b * M / (S * D)    sell at a, buy at b

Each net supply leg is spread over the participant's demand legs in proportion to
their size, and only the matched part M is allocated. Three properties follow, and
the tests hold them:
  * sum over all pairs (self and cross) = min(sum s_n, sum d_n), the hour's offsetting
    volume as bidder_patterns.participant_summary defines it, so the pair table
    reconciles exactly to the offsetting share;
  * no leg is over-allocated: sum_b v(a, b) <= S_a and sum_a v(a, b) <= D_b;
  * the result does not depend on row order.
The allocation is a convention: with several legs on each side, which supply node
"pairs with" which demand node is not observable. `mwh_min`, the sum of
min(S_a, D_b), is reported beside it as an upper bound that uses no allocation (it
double-counts a leg shared by several pairs). It is the measure the BP4 write-up's
"pair volume" corresponds to.

Pairs are ordered: (a, b) sells at a and buys at b; (b, a) is the reverse trade and
is reported as `reverse_mwh`.

Basis: "cleared" is bidder_patterns' estimate against the hourly system energy price
(MCE), not the nodal price (BP-03 replaces it). `--basis submitted` uses all bid MW.

Locations are masked pseudo-node numbers. Per the README's identification policy
(BP-07) only aggregate locations may carry a name, and only with the measurement
behind it: NAMED below holds the two identified in docs/bidder_patterns.md (BP4).
Every other location stays a number until BP-02 (caisopeia #1876, #1877).

Outputs (data/derived, gitignored):
  location_pairs_2025_<basis>.parquet          one row per ordered pair, ranked
  location_pairs_2025_<basis>_holders.parquet  pair x participant x Pacific month
  location_pairs_2025_<basis>.json             totals, reconciliation, top pairs
  location_pairs_2025_<basis>_parts/           per-month checkpoints (resume after a kill)

Built one Pacific month at a time (a whole-year pass put the iMac into memory warn on
BP-01).

Run:  .venv/bin/python src/analysis/location_pairs.py [--basis cleared|submitted]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import DERIVED  # noqa: E402
from db import connect  # noqa: E402
from bidder_patterns import MCE, VIRTUALS, node_hour_positions  # noqa: E402

# Masked location -> name, only where the README policy allows it (hubs and load
# points) and a measurement supports it: docs/bidder_patterns.md, BP4, correlation of
# estimated hourly cleared volume with CAISO's published net cleared virtual volume.
NAMED = {
    878911: "DLAP_PGAE (r = 0.995)",
    695510: "TH_NP15_GEN_ONPEAK (r = 0.995)",
}
BASIS_COLS = {"cleared": ("s_itm", "d_itm"), "submitted": ("s_sub", "d_sub")}
# The flows are summed from millions of products; below this a pair is rounding.
EPS = 1e-9


def pair_flows(con, src: str = "scnh", basis: str = "cleared", out: str = "flows") -> None:
    """Create table `out`: one row per (psc, ts_gmt, sell_node, buy_node) with the
    allocated volume `v` and the unallocated bound `vmin`, from the participant x node
    x hour table `src`. Self pairs (sell_node = buy_node) carry the same-node offset."""
    s, d = BASIS_COLS[basis]
    con.sql(f"""
        create or replace temp table _legs as
        select psc, pnode, ts_gmt,
               least({s}, {d})             x,
               {s} - least({s}, {d})       sn,
               {d} - least({s}, {d})       dn
        from {src} where {s} > 0 or {d} > 0""")
    con.sql("""
        create or replace temp table _tot as
        select psc, ts_gmt, sum(sn) S, sum(dn) D, least(sum(sn), sum(dn)) M
        from _legs group by all having least(sum(sn), sum(dn)) > 0""")
    con.sql(f"""
        create or replace temp table {out} as
        select a.psc, a.ts_gmt, a.pnode sell_node, b.pnode buy_node,
               a.sn * b.dn * t.M / (t.S * t.D) v,
               least(a.sn, b.dn)               vmin
        from _legs a
        join _tot t using (psc, ts_gmt)
        join _legs b on b.psc = a.psc and b.ts_gmt = a.ts_gmt
        where a.sn > 0 and b.dn > 0
        union all
        select psc, ts_gmt, pnode, pnode, x, x from _legs where x > 0""")


def offset_volume(con, src: str = "scnh", basis: str = "cleared") -> pd.DataFrame:
    """Per participant: sum over hours of min(hour supply, hour demand), the numerator
    of bidder_patterns' offsetting share (divided by 2 there it is off * gross / 2)."""
    s, d = BASIS_COLS[basis]
    return con.sql(f"""
        select psc, sum(least(s, d)) offset_mwh, sum(s + d) gross_mwh from (
            select psc, ts_gmt, sum({s}) s, sum({d}) d from {src} group by all)
        group by 1""").df()


ACC = ("holders_acc", "pairhours_acc", "offsets_acc")


def month_partials(con, basis: str, label: str) -> int:
    """Append this month's `flows` to three DuckDB tables (they spill to disk, so a
    year of them never sits in Python memory): holders_acc (pair x psc x month),
    pairhours_acc (pair x month, distinct hours held by anyone) and offsets_acc
    (psc x month offsetting numerator and gross). Returns the month's holder rows."""
    con.sql("""create table if not exists holders_acc (sell_node bigint, buy_node bigint,
               psc bigint, month varchar, mwh double, mwh_min double, hours bigint)""")
    con.sql("""create table if not exists pairhours_acc (sell_node bigint, buy_node bigint,
               month varchar, hours bigint)""")
    con.sql("""create table if not exists offsets_acc (psc bigint, month varchar,
               offset_mwh double, gross_mwh double)""")
    n0 = con.sql("select count(*) from holders_acc").fetchall()[0][0]
    con.sql(f"""insert into holders_acc
        select sell_node, buy_node, psc, '{label}', sum(v), sum(vmin), count(*)
        from flows group by all""")
    con.sql(f"""insert into pairhours_acc
        select sell_node, buy_node, '{label}', count(distinct ts_gmt) from flows group by all""")
    con.register("_off", offset_volume(con, basis=basis))
    con.sql(f"insert into offsets_acc select psc, '{label}', offset_mwh, gross_mwh from _off")
    con.unregister("_off")
    return con.sql("select count(*) from holders_acc").fetchall()[0][0] - n0


def rank_pairs(con) -> pd.DataFrame:
    """One row per ordered pair from holders_acc and pairhours_acc: volume, holders,
    hours held, concentration over holders (HHI of MWh shares), reverse volume, ranks."""
    p = con.sql(f"""
        with hp as (
            select sell_node, buy_node, psc, sum(mwh) mwh, sum(mwh_min) mwh_min,
                   sum(hours) as holder_hours
            from holders_acc group by all),
        p as (
            select sell_node, buy_node, sum(mwh) mwh, sum(mwh_min) mwh_min,
                   count(distinct psc) holders, sum(holder_hours) holder_hours,
                   first(psc order by mwh desc, psc) top_holder
            from hp group by all having sum(mwh) > {EPS}),
        c as (
            select sell_node, buy_node, sum((hp.mwh / p.mwh) ^ 2) hhi,
                   max(hp.mwh / p.mwh) top_share
            from hp join p using (sell_node, buy_node) group by all),
        h as (select sell_node, buy_node, sum(hours) as hours from pairhours_acc group by all)
        select p.*, c.hhi, c.top_share, h.hours,
               case when p.sell_node = p.buy_node then null
                    else coalesce(r.mwh, 0) end reverse_mwh
        from p join c using (sell_node, buy_node) join h using (sell_node, buy_node)
        left join p r on r.sell_node = p.buy_node and r.buy_node = p.sell_node""").df()
    p["self_pair"] = p.sell_node == p.buy_node
    p["mw_when_held"] = p.mwh / p.hours
    p["effective_holders"] = 1.0 / p.hhi
    p["share_of_offset"] = p.mwh / p.mwh.sum()
    p["sell_name"] = p.sell_node.map(NAMED)
    p["buy_name"] = p.buy_node.map(NAMED)
    p = p.sort_values(["mwh", "sell_node", "buy_node"], ascending=[False, True, True])
    p["rank_mwh"] = range(1, len(p) + 1)
    p["rank_holders"] = p.holders.rank(method="min", ascending=False).astype(int)
    p["rank_effective_holders"] = p.effective_holders.rank(method="min", ascending=False).astype(int)
    p["cum_share_of_offset"] = p.share_of_offset.cumsum()
    return p.reset_index(drop=True)


def months() -> list[tuple[str, str, str]]:
    """Pacific calendar months of 2025 as [lo, hi) bounds on the naive-UTC `ts_gmt`.
    The data run from 2025-01-01 08:00 to 2026-01-01 07:00 UTC, which is exactly the
    Pacific year, so every hour lands in one month (07:00 or 08:00 UTC edges by DST)."""
    pt = ZoneInfo("America/Los_Angeles")
    edges = [datetime(2025 + m // 12, m % 12 + 1, 1, tzinfo=pt).astimezone(timezone.utc)
             .strftime("%Y-%m-%d %H:%M:%S") for m in range(13)]
    return [(f"2025-{i + 1:02d}", lo, hi) for i, (lo, hi) in enumerate(zip(edges, edges[1:]))]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--basis", choices=sorted(BASIS_COLS), default="cleared")
    ap.add_argument("--virtuals", default=str(VIRTUALS))
    ap.add_argument("--mce", default=str(MCE))
    ap.add_argument("--out", default=str(DERIVED))
    args = ap.parse_args()
    out = Path(args.out)
    stem = out / f"location_pairs_2025_{args.basis}"

    con = connect(threads=2, memory="3GB")
    # Each finished month is checkpointed to parts/, so a run killed on memory
    # pressure resumes where it stopped instead of starting over.
    parts = Path(f"{stem}_parts")
    parts.mkdir(exist_ok=True)
    t0 = time.time()
    for label, lo, hi in months():
        done = [parts / f"{t}_{label}.parquet" for t in ACC]
        if all(f.exists() for f in done):
            print(f"{label}: checkpoint present, skipped", flush=True)
            continue
        node_hour_positions(con, virtuals=args.virtuals, mce=args.mce,
                            where=f"ts_gmt >= '{lo}' and ts_gmt < '{hi}'")
        pair_flows(con, basis=args.basis)
        n = month_partials(con, args.basis, label)
        for t, f in zip(ACC, done):
            tmp = f.with_suffix(".tmp")
            con.sql(f"copy (select * from {t}) to '{tmp}' (format parquet)")
            con.sql(f"delete from {t}")
            tmp.rename(f)
        print(f"{label}: {n:,} pair-holder rows, {time.time() - t0:.0f}s", flush=True)
    for t in ACC:
        con.sql(f"create or replace table {t} as select * from '{parts}/{t}_*.parquet'")

    pairs = rank_pairs(con)
    off = con.sql("""select psc, sum(offset_mwh) offset_mwh, sum(gross_mwh) gross_mwh
                     from offsets_acc group by 1""").df()
    pairs.to_parquet(f"{stem}.parquet", index=False)
    con.sql(f"copy (select * from holders_acc order by sell_node, buy_node, psc, month) "
            f"to '{stem}_holders.parquet' (format parquet)")
    n_participants = con.sql("select count(distinct psc) from holders_acc").fetchall()[0][0]
    print(f"ranked {len(pairs):,} pairs, {time.time() - t0:.0f}s", flush=True)

    offset_total = float(off.offset_mwh.sum())
    cross = pairs[~pairs.self_pair]
    report = {
        "built_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "basis": args.basis,
        "inputs": {"virtuals": args.virtuals, "mce": args.mce},
        "participants_with_offset": int(n_participants),
        "pairs": int(len(pairs)),
        "cross_pairs": int(len(cross)),
        "self_pairs": int(pairs.self_pair.sum()),
        "gross_mwh": float(off.gross_mwh.sum()),
        "offset_mwh": offset_total,
        "market_offsetting_share": 2 * offset_total / float(off.gross_mwh.sum()),
        "pair_mwh_total": float(pairs.mwh.sum()),
        "reconciliation_abs_error_mwh": abs(float(pairs.mwh.sum()) - offset_total),
        "self_pair_share_of_offset": float(pairs.loc[pairs.self_pair, "mwh"].sum() / offset_total),
        "pairs_for_50pct_of_offset": int((pairs.cum_share_of_offset < 0.5).sum() + 1),
        "pairs_for_90pct_of_offset": int((pairs.cum_share_of_offset < 0.9).sum() + 1),
        "named_locations": {str(k): v for k, v in NAMED.items()},
        "top_pairs": pairs.head(25).drop(columns=["sell_name", "buy_name"]).assign(
            sell_name=pairs.head(25).sell_name.fillna(""),
            buy_name=pairs.head(25).buy_name.fillna("")).round(4).to_dict("records"),
    }
    Path(f"{stem}.json").write_text(json.dumps(report, indent=1, default=str))
    print(json.dumps({k: v for k, v in report.items() if k != "top_pairs"}, indent=1))
    pd.set_option("display.width", 240)
    cols = ["rank_mwh", "sell_node", "buy_node", "sell_name", "buy_name", "mwh", "mwh_min",
            "holders", "effective_holders", "top_share", "hours", "mw_when_held", "reverse_mwh",
            "cum_share_of_offset"]
    print(pairs[cols].head(30).round(3).to_string(index=False))


if __name__ == "__main__":
    main()
