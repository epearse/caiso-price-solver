"""BP3-04: who accounts for submitted virtual supply above the published nodal limit (2024).

caisopeia #911 measured that submitted gross virtual supply exceeds the node's published
`CB_NODAL_LIMITS` supply cap on 24.4 % of the named node-hours of **2024**. The 2025
limits are not on disk, so this attributes the 2024 figure, the one the taxonomy quotes.
All three ladder participants (V143600, V214147, V184269) and V186155 bid in 2024 too.

Per participant and node-hour, submitted MW is the largest `SCHEDULED_BID_X` of its curve,
the same reduction caisopeia's `vb3_cb_bid_deanon._bids_frame` uses, so the per-participant
MW sums to the spine's `sub_inc_mw`. That is checked, not assumed.

A node is named only where caisopeia's current `cb_bid_node_crosswalk_2024` accepts the
link (#1876). For an exceeding node-hour (submitted > cap), a participant X is scored four
ways, because "attributable" has no single meaning:

  present   X has supply bid there.
  but_for   removing X's MW brings the node-hour to or under the cap.
  alone     X's MW by itself is above the cap.
  excess    X's share of the excess MW, sum(min(x, sub - cap)) / sum(sub - cap). Shares
            can add to more than one across participants: each is "how much of the excess
            this participant's MW could cover".

Inputs (read-only): caisopeia data/processed/{cb_nodal_limits_2024, vb_node_hour_2024,
cb_bid_node_crosswalk_2024}.parquet; this repo's data/raw/convergence_bids_2024.parquet.

Run:  .venv/bin/python src/analysis/bp3_nodal_limits.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from analysis.bp3_v186155 import CAISOPEIA, DETAIL, LADDERS, OUT, SUBJECT, XW, _con, _dump  # noqa: E402
from config import RAW  # noqa: E402

PROC = CAISOPEIA / "data/processed"
LIMITS = PROC / "cb_nodal_limits_2024.parquet"
SPINE = PROC / "vb_node_hour_2024.parquet"
BIDS = RAW / "convergence_bids_2024.parquet"


def build(con) -> None:
    con.execute(f"""
        create or replace temp table cap as
        select NODE_ID node,
               strptime(INTERVALSTARTTIME_GMT, '%Y-%m-%dT%H:%M:%S%z')::timestamp ts,
               max(case when PHYSICAL_TYPE = 'Supply Limit' then "LIMIT" end) cap_sup
        from read_parquet('{LIMITS}') group by 1, 2
    """)
    con.execute(f"""
        create or replace temp table sc as
        select x.node_id node, b.BID_INT_START_TIME_GMT ts, b.PSEUDO_SC_ID psc,
               max(b.SCHEDULED_BID_X) mw
        from read_parquet('{BIDS}') b
        join read_parquet('{XW[2024]}') x on x.pseudo_node_id = b.PSEUDO_NODE_ID
        where x.node_id is not null and b.SUPPLY_DEMAND_FLAG = 'Supply'
        group by all
    """)
    con.execute("""
        create or replace temp table nh as
        select s.node, s.ts, sum(s.mw) sub, count(*) n_sc, c.cap_sup
        from sc s join cap c using (node, ts)
        where c.cap_sup is not null
        group by s.node, s.ts, c.cap_sup
    """)


def measure() -> dict:
    con = _con()
    build(con)
    spine = con.execute(f"""
        with sp as (select node_id node, interval_start_utc::timestamp ts, sub_inc_mw
                    from read_parquet('{SPINE}') where sub_inc_mw > 0),
        mine as (select node, ts, sum(mw) sub from sc group by 1, 2)
        select (select count(*) from sp) spine_rows, (select count(*) from mine) my_rows,
               count(*) both_rows,
               avg((abs(m.sub - sp.sub_inc_mw) <= 0.01)::int) agree_001
        from sp join mine m using (node, ts)
    """).df().iloc[0].to_dict()
    head = con.execute("""
        select count(*) rows, count(*) filter (where sub > cap_sup) n_over,
               avg((sub > cap_sup)::int) share_over
        from nh
    """).df().iloc[0].to_dict()

    # Every participant, scored on the exceeding node-hours.
    con.execute("""
        create or replace temp table att as
        select s.psc, n.node, n.ts, s.mw x, n.sub, n.cap_sup cap, n.n_sc
        from nh n join sc s using (node, ts)
        where n.sub > n.cap_sup
    """)
    per = con.execute("""
        with tot as (select count(*) n_over, sum(sub - cap_sup) excess from nh where sub > cap_sup)
        select psc, count(*) present,
               count(*) filter (where sub - x <= cap) but_for,
               count(*) filter (where x > cap) alone,
               sum(least(x, sub - cap)) excess_cover,
               count(*) filter (where n_sc = 1) sole_bidder,
               any_value(tot.n_over) n_over, any_value(tot.excess) excess
        from att, tot group by psc order by but_for desc
    """).df()
    for c in ("present", "but_for", "alone", "sole_bidder"):
        per[f"{c}_share"] = per[c] / per["n_over"]
    per["excess_share"] = per["excess_cover"] / per["excess"]
    per["psc"] = "V" + per["psc"].astype(str)
    per.to_parquet(OUT / "nodal_limits_2024_by_psc.parquet")

    def group(members: tuple[int, ...]) -> dict:
        """The members jointly: removing all of their MW."""
        m = ",".join(str(p) for p in members)
        return con.execute(f"""
            with g as (select node, ts, sum(x) gx, any_value(sub) sub, any_value(cap) cap
                       from att where psc in ({m}) group by 1, 2),
            tot as (select count(*) n_over, sum(sub - cap_sup) excess from nh where sub > cap_sup)
            select count(*)::double / any_value(tot.n_over) present_share,
                   count(*) filter (where sub - gx <= cap)::double / any_value(tot.n_over) but_for_share,
                   sum(least(gx, sub - cap)) / any_value(tot.excess) excess_share
            from g, tot
        """).df().iloc[0].to_dict()

    # Exceedances by cap size (caisopeia #911's table), with the ladders' and V186155's part.
    bands = con.execute(f"""
        select case when cap_sup >= 100 then 'a >=100' when cap_sup >= 10 then 'b 10-100'
                    when cap_sup >= 1 then 'c 1-10' when cap_sup > 0.01 then 'd 0.01-1'
                    else 'e <=0.01' end band,
               count(*) rows, count(*) filter (where sub > cap_sup) n_over
        from nh group by 1 order by 1
    """).df()
    by_band = con.execute(f"""
        select case when cap >= 100 then 'a >=100' when cap >= 10 then 'b 10-100'
                    when cap >= 1 then 'c 1-10' when cap > 0.01 then 'd 0.01-1'
                    else 'e <=0.01' end band, psc,
               count(*) filter (where sub - x <= cap) but_for
        from att where psc in {DETAIL} group by all order by all
    """).df()
    sizes = con.execute(f"""
        select psc, quantile_cont(mw, 0.5) median_block_mw, count(*) node_hours,
               avg((mw > cap_sup)::int) share_alone_over_cap
        from sc join cap using (node, ts) where psc in {DETAIL} and cap_sup is not null
        group by psc order by psc
    """).df()
    top = per.head(10)[["psc", "present_share", "but_for_share", "alone_share",
                        "excess_share", "sole_bidder_share"]]
    res = {
        "spine_check": spine,
        "headline": head,
        "by_cap_band": bands.to_dict(orient="records"),
        "named": {f"V{p}": per[per.psc == f"V{p}"].drop(columns="psc").to_dict(orient="records")
                  for p in DETAIL},
        "ladders_jointly": group(LADDERS),
        "ladders_and_subject_jointly": group((*LADDERS, SUBJECT)),
        "top10_by_but_for": top.to_dict(orient="records"),
        "n_participants_over": int(len(per)),
        "detail_by_band": by_band.to_dict(orient="records"),
        "block_sizes": sizes.to_dict(orient="records"),
    }
    _dump("nodal_limits_2024", res)
    return res


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2, default=float)[:8000])
