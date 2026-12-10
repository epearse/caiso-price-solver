"""BP-03: cleared virtual positions by participant, location and hour, judged against
each location's own day-ahead price, with the reconciliation error stated
(caisopeia #1878).

Every 2025 virtual block is cleared by bp3_v186155.blocks_view (caisopeia #1881):
a supply block clears when its price is at or below the price, a demand block when at
or above, where the price is the day-ahead LMP at the block's location if caisopeia's
crosswalk names it, and the hourly system energy price (MCE) otherwise. Unnamed
locations keep the system-price version and are flagged `basis = 'sys'`; nothing is
dropped. Both versions are carried on every row, so the gain from the location price is
measurable row by row.

The crosswalk is read from $CAISOPEIA/data/processed/cb_bid_node_crosswalk_2025.parquet.
It must be the post-#1877 version (it carries `link_basis`); the script refuses an
older one rather than silently using fewer names.

Writes (data/derived, gitignored)
  nodal_clearing_2025.parquet   one row per (psc, pnode, ts_gmt):
      node, basis ('loc' | 'sys'), link_basis (support_signature | mw_correlation | null),
      sub_supply_mw, sub_demand_mw                submitted
      clr_supply_mw, clr_demand_mw, net_mw        cleared at the location price
                                                  (MCE where basis = 'sys')
      clr_supply_sys_mw, clr_demand_sys_mw, net_sys_mw   cleared at MCE, for comparison
  nodal_clearing_2025_reconciliation.json
      the estimated net per named node-hour (summed over participants) against the
      published net cleared award (ENE_CB_CLR_AWARDS), at the location price and at
      MCE: overall, by link basis, and at the two BP4 locations

Run:  CAISOPEIA=<caisopeia checkout on main> .venv/bin/python src/analysis/nodal_clearing.py [--reconcile-only]
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import CB_CLR, DERIVED  # noqa: E402
from db import connect  # noqa: E402
from analysis.bp3_v186155 import XW, blocks_view  # noqa: E402

OUT = DERIVED / "nodal_clearing_2025.parquet"
REPORT = DERIVED / "nodal_clearing_2025_reconciliation.json"
BP4_LOCATIONS = ("DLAP_PGAE-APND", "TH_NP15_GEN_ONPEAK-APND")
TOL = 0.1   # MW


def require_current_crosswalk(con) -> None:
    cols = {r[0] for r in con.execute(f"describe select * from read_parquet('{XW[2025]}')").fetchall()}
    if "link_basis" not in cols:
        raise SystemExit(f"{XW[2025]} predates caisopeia #1877 (no link_basis column). "
                         "Point CAISOPEIA at a checkout of caisopeia's main.")


def build(con, out: Path | None = None) -> None:
    out = out or OUT
    con.execute(f"""
        create or replace temp table xwb as
        select pseudo_node_id as pnode, link_basis from read_parquet('{XW[2025]}')
    """)
    con.execute("""
        create or replace temp table pos as
        select psc, pnode, ts_gmt, any_value(node) as node, any_value(basis) as basis,
               sum(mw) filter (where side = 'supply') as sub_supply_mw,
               sum(mw) filter (where side = 'demand') as sub_demand_mw,
               sum(clr_loc) filter (where side = 'supply') as clr_supply_mw,
               sum(clr_loc) filter (where side = 'demand') as clr_demand_mw,
               sum(clr_sys) filter (where side = 'supply') as clr_supply_sys_mw,
               sum(clr_sys) filter (where side = 'demand') as clr_demand_sys_mw
        from cb group by psc, pnode, ts_gmt
    """)
    con.execute("""
        create or replace temp table pos2 as
        select p.* replace (coalesce(sub_supply_mw, 0) as sub_supply_mw,
                            coalesce(sub_demand_mw, 0) as sub_demand_mw,
                            coalesce(clr_supply_mw, 0) as clr_supply_mw,
                            coalesce(clr_demand_mw, 0) as clr_demand_mw,
                            coalesce(clr_supply_sys_mw, 0) as clr_supply_sys_mw,
                            coalesce(clr_demand_sys_mw, 0) as clr_demand_sys_mw),
               x.link_basis
        from pos p left join xwb x using (pnode)
    """)
    con.execute(f"""
        copy (select psc, pnode, node, ts_gmt, basis, link_basis,
                     sub_supply_mw, sub_demand_mw,
                     clr_supply_mw, clr_demand_mw, clr_supply_mw - clr_demand_mw as net_mw,
                     clr_supply_sys_mw, clr_demand_sys_mw,
                     clr_supply_sys_mw - clr_demand_sys_mw as net_sys_mw
              from pos2 order by ts_gmt, psc, pnode)
        to '{out}' (format parquet, compression zstd)
    """)


def _stats(con, where: str = "true") -> dict:
    r = con.execute(f"""
        select count(*) n,
               count(*) filter (where est is null) published_not_estimated,
               count(*) filter (where pub = 0 and est <> 0) estimated_not_published,
               avg((abs(coalesce(est, 0) - pub) <= {TOL})::int) within_tol_loc,
               avg((abs(coalesce(est_sys, 0) - pub) <= {TOL})::int) within_tol_sys,
               avg(abs(coalesce(est, 0) - pub)) mae_loc_mw,
               avg(abs(coalesce(est_sys, 0) - pub)) mae_sys_mw,
               avg(abs(pub)) mean_abs_pub_mw,
               sum(abs(coalesce(est, 0) - pub)) / nullif(sum(abs(pub)), 0) rel_abs_err_loc,
               sum(abs(coalesce(est_sys, 0) - pub)) / nullif(sum(abs(pub)), 0) rel_abs_err_sys,
               corr(coalesce(est, 0), pub) r_loc, corr(coalesce(est_sys, 0), pub) r_sys
        from rec where {where}
    """).df().iloc[0]
    return {k: (None if v != v else float(v)) for k, v in r.items()}


def reconcile(con) -> dict:
    # Summed over participants and over pseudo nodes that name the same real node.
    con.execute(f"""
        create or replace temp table rec as
        with est as (
          select node, ts_gmt, sum(net_mw) est, sum(net_sys_mw) est_sys,
                 string_agg(distinct link_basis, ',') link_basis
          from read_parquet('{OUT}') where basis = 'loc' group by all),
        pub as (
          select NODE_ID node,
                 strptime(INTERVALSTARTTIME_GMT, '%Y-%m-%dT%H:%M:%S%z')::timestamp ts_gmt,
                 sum(MW) pub
          from read_parquet('{CB_CLR}') group by all)
        select coalesce(e.node, p.node) node, coalesce(e.ts_gmt, p.ts_gmt) ts_gmt,
               e.est, e.est_sys, coalesce(p.pub, 0) pub, e.link_basis
        from est e full join pub p on e.node = p.node and e.ts_gmt = p.ts_gmt
        where coalesce(e.node, p.node) in (select distinct node from read_parquet('{OUT}')
                                           where basis = 'loc')
    """)
    mix = con.execute(f"""
        select basis, coalesce(link_basis, 'none') link_basis,
               sum(sub_supply_mw + sub_demand_mw) sub_mwh,
               sum(clr_supply_mw + clr_demand_mw) clr_mwh,
               count(distinct pnode) pnodes
        from read_parquet('{OUT}') group by all order by 1, 2
    """).df()
    loc_rows = con.execute(f"select count(*), count(distinct psc), count(distinct pnode) "
                           f"from read_parquet('{OUT}')").fetchone()
    return dict(
        built_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        crosswalk=str(XW[2025]),
        tolerance_mw=TOL,
        rows=int(loc_rows[0]), participants=int(loc_rows[1]), pseudo_nodes=int(loc_rows[2]),
        basis_mix=mix.round(1).to_dict("records"),
        named_node_hours=_stats(con),
        by_link_basis={lb: _stats(con, f"link_basis = '{lb}'")
                       for lb in ("support_signature", "mw_correlation")},
        # Trade days with no bid data at all (2025-07-01 is absent from
        # convergence_bids_2025.parquet: 364 of 365 days) leave published awards with
        # nothing to estimate them from. Counted apart, not hidden in the error.
        published_on_days_without_bids=int(con.execute(f"""
            with d as (select distinct (timezone('America/Los_Angeles', timezone('UTC', ts_gmt)))::date dd
                       from read_parquet('{OUT}'))
            select count(*) from rec
            where est is null and (timezone('America/Los_Angeles', timezone('UTC', ts_gmt)))::date
                  not in (select dd from d)""").fetchone()[0]),
        trade_days_without_bids=[str(r[0]) for r in con.execute(f"""
            with d as (select distinct (timezone('America/Los_Angeles', timezone('UTC', ts_gmt)))::date dd
                       from read_parquet('{OUT}'))
            select g::date from range(date '2025-01-01', date '2026-01-01', interval 1 day) t(g)
            where g::date not in (select dd from d) order by 1""").fetchall()],
        mixed_link_basis_node_hours=int(con.execute(
            "select count(*) from rec where link_basis like '%,%'").fetchone()[0]),
        bp4_locations={n: _stats(con, f"node = '{n}'") for n in BP4_LOCATIONS},
        note=("est = this table's net cleared MW summed per real node-hour; pub = "
              "ENE_CB_CLR_AWARDS net MW (supply positive). 'sys' rows are excluded from "
              "the node check because their location is unknown."),
    )


def main() -> None:
    con = connect(threads=2, memory="3GB")
    require_current_crosswalk(con)
    if "--reconcile-only" in sys.argv:
        rep = reconcile(con)
        REPORT.write_text(json.dumps(rep, indent=2, default=float) + "\n")
        print(json.dumps(rep, indent=2, default=float))
        return
    parts = DERIVED / ".tmp" / "nodal_clearing_parts"
    parts.mkdir(parents=True, exist_ok=True)
    for m in range(1, 13):
        lo = f"2025-{m:02d}-01"
        hi = f"2025-{m + 1:02d}-01" if m < 12 else "2026-02-01"
        blocks_view(con, lo, hi)
        build(con, parts / f"m{m:02d}.parquet")
        con.execute("drop table cb")
        print(f"month {m:02d} written", flush=True)
    con.execute(f"copy (select * from read_parquet('{parts}/m*.parquet')) "
                f"to '{OUT}' (format parquet, compression zstd)")
    for f in parts.glob("m*.parquet"):
        f.unlink()
    rep = reconcile(con)
    REPORT.write_text(json.dumps(rep, indent=2, default=float) + "\n")
    print(json.dumps(rep, indent=2, default=float))


if __name__ == "__main__":
    main()
