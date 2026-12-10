"""Two-year participant history, 2024-2025: a monthly panel per virtual participant
and a dated list of behavioural breaks (BP-05, caisopeia #1878).

Participant numbers (PSEUDO_SC_ID) persist across the two files, so a participant
can be followed from January 2024 to December 2025. Pseudo-node numbers are NOT
assumed to persist: the panel counts locations per month and never compares a 2024
node number with a 2025 one. `summary` reports how far the two node sets overlap.

Per participant and Pacific trade month:
  sub_supply_mwh, sub_demand_mwh   submitted MW-hours, each side
  clr_supply_mwh, clr_demand_mwh   "cleared" MW-hours, this project's estimate
                                   (bidder_patterns.py): a supply block clears if its
                                   price <= the hour's system energy price (MCE), a
                                   demand block if >= MCE. It ignores congestion and
                                   loss; BP-03 replaces it with the location's own
                                   price. Blocks in an hour with no MCE are counted
                                   in no_mce_mwh and in neither cleared column.
  locations                        distinct pseudo-nodes bid
  hours_active                     hours with any bid
  offset_sub, offset_clr           2 * sum_h min(S_h, D_h) / sum_h (S_h + D_h): the
                                   share of the book that is offset by the
                                   participant's own other side in the same hour,
                                   anywhere (bidder_patterns.py's definition)
  dist_median                      MW-weighted median distance of bids from MCE, in
                                   $/MWh, signed so that positive means the bid clears
                                   by that margin (supply: MCE - price; demand:
                                   price - MCE); $1 buckets, clipped to +-1,200
  near_share                       share of submitted MW priced within $5 of MCE

Breaks (screening thresholds, not findings; a break is a date to look at):
  entry        first active month, if after January 2024
  exit         last active month, if before December 2025
  reentry      first active month after one or more inactive months
  volume       submitted MWh at least 3x, or at most 1/3, the median of the three
               preceding months, all three active
  offset       offset_sub moves by at least 0.25 from that median
  side_mix     supply share of submitted MWh moves by at least 0.40 from that median
A break in January 2025 compares across the two source files and is flagged
`across_files`.

Writes data/derived/participant_month_2024_2025.parquet,
participant_breaks_2024_2025.parquet and participant_history_2024_2025.json.

    .venv/bin/python src/analysis/participant_history.py
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import DERIVED  # noqa: E402
from db import connect  # noqa: E402

YEARS = {
    2024: (DERIVED / "virtuals_hourly_2024.parquet", DERIVED / "mce_hourly_2024.parquet"),
    2025: (DERIVED / "virtuals_hourly.parquet", DERIVED / "mce_hourly.parquet"),
}
PANEL = DERIVED / "participant_month_2024_2025.parquet"
BREAKS = DERIVED / "participant_breaks_2024_2025.parquet"
SUMMARY = DERIVED / "participant_history_2024_2025.json"

VOLUME_RATIO = 3.0
OFFSET_DELTA = 0.25
SIDE_DELTA = 0.40
NEAR = 5.0
CLIP = 1200


def month_panel(con, virtuals: str, mce: str) -> pd.DataFrame:
    """Participant x Pacific month for one source file."""
    con.execute(f"""
        create or replace temp table blk as
        select v.psc, v.pnode, v.side, v.ts_gmt, v.mw, v.price, m.mce,
               strftime(timezone('America/Los_Angeles', timezone('UTC', v.ts_gmt)), '%Y-%m') as month,
               case when m.mce is null then null
                    when v.side = 'supply' then m.mce - v.price
                    else v.price - m.mce end as dist
        from read_parquet('{virtuals}') v left join read_parquet('{mce}') m using (ts_gmt)
    """)
    hourly = con.execute("""
        with h as (
          select psc, month, ts_gmt,
                 sum(mw) filter (where side = 'supply') as s,
                 sum(mw) filter (where side = 'demand') as d,
                 sum(mw) filter (where side = 'supply' and dist >= 0) as sc,
                 sum(mw) filter (where side = 'demand' and dist >= 0) as dc,
                 sum(mw) filter (where dist is null) as nm
          from blk group by all)
        select psc, month, count(*) as hours_active,
               coalesce(sum(s), 0) as sub_supply_mwh, coalesce(sum(d), 0) as sub_demand_mwh,
               coalesce(sum(sc), 0) as clr_supply_mwh, coalesce(sum(dc), 0) as clr_demand_mwh,
               coalesce(sum(nm), 0) as no_mce_mwh,
               2 * sum(least(coalesce(s, 0), coalesce(d, 0))) / nullif(sum(coalesce(s, 0) + coalesce(d, 0)), 0) as offset_sub,
               2 * sum(least(coalesce(sc, 0), coalesce(dc, 0))) / nullif(sum(coalesce(sc, 0) + coalesce(dc, 0)), 0) as offset_clr
        from h group by all
    """).df()
    locs = con.execute("select psc, month, count(distinct pnode) as locations from blk group by all").df()
    dist = con.execute(f"""
        select psc, month, greatest(least(round(dist), {CLIP}), -{CLIP}) as b, sum(mw) as mw,
               sum(mw) filter (where abs(dist) <= {NEAR}) as near
        from blk where dist is not null group by all
    """).df()
    d = dist.sort_values(["psc", "month", "b"])
    d["cum"] = d.groupby(["psc", "month"]).mw.cumsum()
    tot = d.groupby(["psc", "month"]).mw.transform("sum")
    med = d[d.cum >= tot / 2].groupby(["psc", "month"]).b.first().rename("dist_median")
    near = (d.groupby(["psc", "month"]).near.sum() / d.groupby(["psc", "month"]).mw.sum()).rename("near_share")
    out = (hourly.merge(locs, on=["psc", "month"])
           .merge(med.reset_index(), on=["psc", "month"], how="left")
           .merge(near.reset_index(), on=["psc", "month"], how="left"))
    return out


def breaks(panel: pd.DataFrame, months: list[str]) -> pd.DataFrame:
    """Dated breaks from a participant x month panel over the ordered `months`."""
    rows = []
    first, last = months[0], months[-1]
    across = "2025-01"
    for psc, g in panel.groupby("psc"):
        g = g.set_index("month").reindex(months)
        sub = (g.sub_supply_mwh.fillna(0) + g.sub_demand_mwh.fillna(0))
        active = sub > 0
        act = [m for m in months if active[m]]
        if not act:
            continue
        if act[0] != first:
            rows.append(dict(psc=psc, month=act[0], kind="entry"))
        if act[-1] != last:
            rows.append(dict(psc=psc, month=act[-1], kind="exit"))
        for i in range(1, len(months)):
            m = months[i]
            if active[m] and not active[months[i - 1]] and any(active[x] for x in months[:i]):
                gap = 0
                j = i - 1
                while j >= 0 and not active[months[j]]:
                    gap, j = gap + 1, j - 1
                rows.append(dict(psc=psc, month=m, kind="reentry", before=float(gap), after=None,
                                 metric="inactive_months"))
            if i < 3 or not active[m] or not all(active[months[k]] for k in range(i - 3, i)):
                continue
            prev = months[i - 3:i]
            share = g.sub_supply_mwh.fillna(0) / sub.where(sub > 0)
            checks = (
                ("volume", "sub_mwh", sub[prev].median(), sub[m],
                 lambda b, a: a >= VOLUME_RATIO * b or a <= b / VOLUME_RATIO),
                ("offset", "offset_sub", g.offset_sub[prev].median(), g.offset_sub[m],
                 lambda b, a: abs(a - b) >= OFFSET_DELTA),
                ("side_mix", "supply_share", share[prev].median(), share[m],
                 lambda b, a: abs(a - b) >= SIDE_DELTA),
            )
            for kind, metric, b, a, hit in checks:
                if pd.notna(b) and pd.notna(a) and hit(b, a):
                    rows.append(dict(psc=psc, month=m, kind=kind, metric=metric,
                                     before=float(b), after=float(a)))
    out = pd.DataFrame(rows, columns=["psc", "month", "kind", "metric", "before", "after"])
    out["across_files"] = out.month == across
    return out.sort_values(["month", "psc", "kind"]).reset_index(drop=True)


def main() -> None:
    con = connect(threads=2, memory="3GB")
    parts = []
    for year, (v, m) in YEARS.items():
        p = month_panel(con, str(v), str(m))
        p["source_year"] = year
        parts.append(p)
        print(f"{year}: {len(p):,} participant-months", flush=True)
    panel = pd.concat(parts, ignore_index=True)
    # A Pacific month is wholly in one file except at the year edge, where the file
    # for the next trade day holds no hours of the previous month; keep the file
    # whose year matches the month.
    panel = panel[panel.month.str[:4].astype(int) == panel.source_year].drop(columns="source_year")
    panel = panel.sort_values(["psc", "month"]).reset_index(drop=True)
    months = [f"{y}-{mm:02d}" for y in (2024, 2025) for mm in range(1, 13)]
    br = breaks(panel, months)
    panel.to_parquet(PANEL, index=False)
    br.to_parquet(BREAKS, index=False)

    node_sets = {y: set(r[0] for r in con.execute(
        f"select distinct pnode from read_parquet('{v}')").fetchall()) for y, (v, _) in YEARS.items()}
    p24 = set(panel[panel.month < "2025"].psc)
    p25 = set(panel[panel.month >= "2025"].psc)
    no_mce = con.execute(" union all ".join(
        f"select {y} y, count(distinct ts_gmt) filter (where mce is null) from "
        f"(select ts_gmt from read_parquet('{v}')) left join read_parquet('{m}') using (ts_gmt)"
        for y, (v, m) in YEARS.items())).fetchall()
    summary = dict(
        built_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        participant_months=len(panel), months=len(set(panel.month)),
        participants=dict(y2024=len(p24), y2025=len(p25), both=len(p24 & p25),
                          only_2024=len(p24 - p25), only_2025=len(p25 - p24)),
        pseudo_nodes=dict(y2024=len(node_sets[2024]), y2025=len(node_sets[2025]),
                          numbers_in_both=len(node_sets[2024] & node_sets[2025]),
                          note="node numbers are not assumed to mean the same location across years"),
        bid_hours_without_mce={str(y): int(n) for y, n in no_mce},
        breaks_by_kind=br.kind.value_counts().to_dict(),
        breaks_across_files=int(br.across_files.sum()),
        thresholds=dict(volume_ratio=VOLUME_RATIO, offset_delta=OFFSET_DELTA,
                        side_mix_delta=SIDE_DELTA, near_usd=NEAR, trailing_months=3),
    )
    SUMMARY.write_text(json.dumps(summary, indent=2, default=str))
    print(json.dumps(summary, indent=2, default=str))


if __name__ == "__main__":
    main()
