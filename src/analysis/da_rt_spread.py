"""Hourly day-ahead minus real-time price at every virtual-bidding location, 2025
(BP-01, caisopeia #1878).

A virtual position settles on the day-ahead price minus the 15-minute real-time
(FMM) price at its own location (CAISO tariff 11.3). This builds that spread once,
for every location that has a cleared virtual award in 2025 (ENE_CB_CLR_AWARDS,
which includes the trading hubs and load aggregation points), by component:

    spread_<k> = da_<k> - rt_<k>,   k in lmp, mce, mcc, mcl

Positive spread pays virtual supply; negative pays virtual demand.

Inputs, all already on disk (no OASIS pull):
  - day-ahead: data/raw/2025-DAM-LMP-full.parquet (PRC_LMP, DAM, hourly)
  - real-time: data/raw/rt_fmm_virtual_nodes_2025.parquet, the hourly mean of the
    four 15-minute FMM intervals per node, with the count of intervals averaged.
    The 5-minute (RTD) price is not used: virtual awards do not settle on it.

Hour key: UTC hour start (`ts_gmt`), the same key as `node_hour/`. Keying on UTC
makes the 23-hour (2025-03-09) and 25-hour (2025-11-02) Pacific days ordinary: each
has 23 and 25 UTC hours, nothing is duplicated or dropped. The coverage report checks
this.

Outputs (data/derived, gitignored):
  da_rt_spread_2025/month=MM.parquet  one row per (ts_gmt, node); da_rows / rt_rows
                                      are source rows behind it (4 = one per component)
  da_rt_spread_2025_coverage.json     what is priced, what is not, and why

Coverage is reported, never filled: a location-hour without one leg keeps a null
spread, and an hour whose real-time mean rests on fewer than four intervals carries
its `rt_intervals` count so a reader can drop it.

Run:  .venv/bin/python src/analysis/da_rt_spread.py
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import CB_CLR, DAM_LMP, DERIVED, RT_FMM_NODES  # noqa: E402
from db import connect  # noqa: E402

KINDS = ("LMP", "MCE", "MCC", "MCL")
TS = "strptime(INTERVALSTARTTIME_GMT, '%Y-%m-%dT%H:%M:%S%z')::timestamp"
OUT = DERIVED / "da_rt_spread_2025"            # month=MM.parquet, like node_hour/
COVERAGE = DERIVED / "da_rt_spread_2025_coverage.json"
AGGREGATE_PREFIXES = ("DLAP_", "TH_", "SLAP_", "ELAP_")
# Pacific days whose length is not 24 hours in 2025.
DST_DAYS = {"2025-03-09": 23, "2025-11-02": 25}


def build(con, dam: str, fmm: str, clr: str, lo: str | None = None, hi: str | None = None):
    """Create temp table `spread`: one row per (ts_gmt, node) in the award set,
    for UTC hours in [lo, hi) when a window is given.

    The row set is every award location crossed with every UTC hour either leg
    holds, so a missing leg shows as null rather than as a missing row."""
    # The GMT strings all end -00:00 (checked on the 2025 file), so a string compare
    # on the date prefix is the UTC window, and parquet can prune on it.
    win_da = f"and INTERVALSTARTTIME_GMT >= '{lo}' and INTERVALSTARTTIME_GMT < '{hi}'" if lo else ""
    win_rt = f"and ts_gmt >= '{lo}' and ts_gmt < '{hi}'" if lo else ""
    pivot_da = ", ".join(f"avg(MW) filter (where LMP_TYPE = '{k}') as da_{k.lower()}" for k in KINDS)
    pivot_rt = ", ".join(f"avg(fmm) filter (where kind = '{k}') as rt_{k.lower()}" for k in KINDS)
    spreads = ", ".join(f"da_{k} - rt_{k} as spread_{k}" for k in (x.lower() for x in KINDS))
    con.execute(f"""
        create or replace temp table nodes as
        select distinct NODE_ID as node from read_parquet('{clr}')
    """)
    con.execute(f"""
        create or replace temp table da as
        select {TS} as ts_gmt, NODE_ID as node, {pivot_da},
               count(*) as da_rows
        from read_parquet('{dam}')
        where MARKET_RUN_ID = 'DAM' and NODE_ID in (select node from nodes) {win_da}
        group by 1, 2
    """)
    con.execute(f"""
        create or replace temp table rt as
        select ts_gmt, node, {pivot_rt},
               min(intervals) as rt_intervals, count(*) as rt_rows
        from read_parquet('{fmm}')
        where node in (select node from nodes) {win_rt}
        group by 1, 2
    """)
    con.execute(f"""
        create or replace temp table spread as
        with hours as (select ts_gmt from da union select ts_gmt from rt)
        select h.ts_gmt, n.node,
               da.da_lmp, da.da_mce, da.da_mcc, da.da_mcl,
               rt.rt_lmp, rt.rt_mce, rt.rt_mcc, rt.rt_mcl,
               {spreads},
               rt.rt_intervals::tinyint as rt_intervals,
               da.da_rows, rt.rt_rows
        from hours h cross join nodes n
        left join da on da.ts_gmt = h.ts_gmt and da.node = n.node
        left join rt on rt.ts_gmt = h.ts_gmt and rt.node = n.node
    """)


def coverage(con, clr: str) -> dict:
    q = lambda s: con.execute(s).fetchone()  # noqa: E731
    n_nodes, n_hours, rows = q("select count(distinct node), count(distinct ts_gmt), count(*) from spread")
    first, last = q("select min(ts_gmt), max(ts_gmt) from spread")
    both, da_only, rt_only, neither = q("""
        select count(*) filter (where da_lmp is not null and rt_lmp is not null),
               count(*) filter (where da_lmp is not null and rt_lmp is null),
               count(*) filter (where da_lmp is null and rt_lmp is not null),
               count(*) filter (where da_lmp is null and rt_lmp is null)
        from spread""")
    partial = dict(con.execute("""
        select rt_intervals, count(*) from spread where rt_intervals is not null
        group by 1 order by 1""").fetchall())
    dup_da, dup_rt = q("select count(*) filter (where da_rows > 4), count(*) filter (where rt_rows > 4) from spread")
    # Components should add up: LMP = MCE + MCC + MCL on each leg.
    add_da, add_rt = q("""
        select max(abs(da_lmp - da_mce - da_mcc - da_mcl)), max(abs(rt_lmp - rt_mce - rt_mcc - rt_mcl))
        from spread""")
    # Cleared MW priced: share of |award MW| at node-hours with both legs.
    priced = q(f"""
        with aw as (select {TS} as ts_gmt, NODE_ID as node, sum(abs(MW)) as mw
                    from read_parquet('{clr}') group by 1, 2)
        select sum(aw.mw) filter (where s.spread_lmp is not null) / sum(aw.mw), sum(aw.mw)
        from aw left join spread s using (ts_gmt, node)""")
    # DST: hours per Pacific operating day on the UTC key.
    day_len = dict(con.execute("""
        select strftime(day, '%Y-%m-%d'), n from (
          select (timezone('America/Los_Angeles', timezone('UTC', ts_gmt)))::date as day,
                 count(distinct ts_gmt) as n
          from spread group by 1)
        where n <> 24""").fetchall())
    # Per-node shortfall: which locations miss hours, and on which leg.
    short = con.execute("""
        select node, count(*) filter (where da_lmp is null) as da_missing,
               count(*) filter (where rt_lmp is null) as rt_missing,
               count(*) filter (where rt_intervals < 4) as rt_partial
        from spread group by 1
        having da_missing > 0 or rt_missing > 0 or rt_partial > 0
        order by rt_missing + da_missing desc, node""").df()
    aggregates = con.execute(f"""
        select node, count(*) filter (where spread_lmp is not null) as priced_hours,
               avg(spread_lmp) as mean_spread_lmp, avg(spread_mce) as mean_spread_mce,
               avg(spread_mcc) as mean_spread_mcc, avg(spread_mcl) as mean_spread_mcl
        from spread
        where {' or '.join(f"starts_with(node, '{p}')" for p in AGGREGATE_PREFIXES)}
        group by 1 order by 1""").df()
    return dict(
        built_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        inputs=dict(day_ahead=str(DAM_LMP.name), real_time=str(RT_FMM_NODES.name), locations=str(CB_CLR.name)),
        hour_key="ts_gmt = UTC hour start, same as node_hour/",
        locations=int(n_nodes), hours=int(n_hours), rows=int(rows),
        first_hour=str(first), last_hour=str(last),
        rows_both_legs=int(both), rows_da_only=int(da_only), rows_rt_only=int(rt_only),
        rows_neither=int(neither), share_rows_priced=both / rows,
        rt_intervals_histogram={str(k): int(v) for k, v in partial.items()},
        duplicate_source_rows=dict(day_ahead=int(dup_da), real_time=int(dup_rt)),
        components_add_up_max_abs=dict(day_ahead=add_da, real_time=add_rt),
        cleared_mw_priced_share=priced[0], cleared_mw_total=priced[1],
        pacific_days_not_24h=day_len, pacific_days_expected_not_24h=DST_DAYS,
        locations_with_gaps=short.to_dict("records"),
        aggregate_locations=aggregates.round(4).to_dict("records"),
    )


def main() -> None:
    # One UTC month at a time: the whole year in one pass (30.8 M location-hours)
    # put the iMac into memory-pressure warn within 20 s, six launches out of six.
    con = connect(threads=2, memory="3GB")  # TimeZone=UTC: ts_gmt is naive UTC
    OUT.mkdir(exist_ok=True)
    for m in range(1, 13):
        lo = f"2025-{m:02d}-01"
        hi = f"2025-{m + 1:02d}-01" if m < 12 else "2026-02-01"   # last Pacific hour is Jan 1 07:00 UTC
        build(con, str(DAM_LMP), str(RT_FMM_NODES), str(CB_CLR), lo, hi)
        con.execute(f"""copy (select * from spread order by node, ts_gmt)
                        to '{OUT}/month={m:02d}.parquet' (format parquet, compression zstd)""")
        print(f"month {m:02d} written", flush=True)
    con.execute("drop table spread")
    con.execute(f"create view spread as select * from read_parquet('{OUT}/month=*.parquet')")
    cov = coverage(con, str(CB_CLR))
    COVERAGE.write_text(json.dumps(cov, indent=2, default=str))
    print(json.dumps({k: v for k, v in cov.items()
                      if k not in ("locations_with_gaps", "aggregate_locations")}, indent=2, default=str))
    print(f"locations with any gap: {len(cov['locations_with_gaps'])}")


if __name__ == "__main__":
    main()
