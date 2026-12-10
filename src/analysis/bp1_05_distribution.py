"""BP1-05 (caisopeia #1879): the offsetting distribution, redone on cleared megawatts at
each location's own day-ahead price, for 2024 as well as 2025, and split by hub or load
point against individual nodes.

The chart it replaces (docs/img/bp1_offset_distribution.svg, from bidder_patterns.py)
judged every bid against the hourly system energy price (MCE) and covered 2025 only.

Clearing rule (the same as BP-03, nodal_clearing.py): a supply block clears when its
price is at or below the price, a demand block when at or above, where the price is the
day-ahead LMP at the block's location if caisopeia's crosswalk names it, and MCE
otherwise (flagged basis = 'sys'). Both versions are carried, so the change made by the
location price is measured, not assumed.

  2025  read from BP-03's data/derived/nodal_clearing_2025.parquet.
  2024  built here into data/derived/nodal_clearing_2024.parquet, the same schema, from
        BP-05's virtuals_hourly_2024.parquet and mce_hourly_2024.parquet, caisopeia's
        cb_bid_node_crosswalk_2024.parquet and the 2024 grid day-ahead LMP
        (caisopeia data/raw/pnode/vb0_06_dam_lmp_2024.parquet, #1094). It is reconciled
        against the published 2024 net cleared awards (caisopeia
        data/processed/cb_clr_awards_2024.parquet) in the same way as BP-03.

Offsetting share of a participant = 2 * sum_h min(S_h, D_h) / sum_h (S_h + D_h), with S
and D its cleared supply and demand MW in hour h, summed over all its locations: the
quantity bidder_patterns.participant_summary calls off_itm.

Location class: 'hub' is a trading hub (TH_*) or default load aggregation point (DLAP_*)
as named by the crosswalk; 'node' is everything else (individual pricing nodes, other
aggregated nodes such as POD_* resource aggregates, and the locations the crosswalk does
not name). All six trading-hub and four DLAP locations are named in both years; the
script checks this rather than assuming it, so no hub can hide among the unnamed.
Because min is superadditive, a participant's offset splits exactly into
  within hubs   2 * sum_h min(S_hub, D_hub)
  within nodes  2 * sum_h min(S_node, D_node)
  across        the rest: supply at one class matched by demand at the other.

Run:  CAISOPEIA=<caisopeia checkout on main> .venv/bin/python src/analysis/bp1_05_distribution.py
          [--skip-2024-build]   (reuse nodal_clearing_2024.parquet)
Writes
  data/derived/nodal_clearing_2024.parquet, nodal_clearing_2024_reconciliation.json
  data/derived/bp1/bp1_05_participants.parquet   psc x year x basis: shares and volumes
  data/derived/bp1/bp1_05_summary.json           histograms, counts, the class split
  docs/img/bp1_05_offset_distribution.svg        the corrected chart

Participant codes are the feed's pseudonyms; locations appear only as hub classes. No
participant is named and nothing here clears one.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import DERIVED  # noqa: E402
from db import connect  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
CAISOPEIA = Path(os.environ.get("CAISOPEIA", Path.home() / "source/energy/caisopeia"))
XW = {y: CAISOPEIA / f"data/processed/cb_bid_node_crosswalk_{y}.parquet" for y in (2024, 2025)}
LMP_2024 = CAISOPEIA / "data/raw/pnode/vb0_06_dam_lmp_2024.parquet"
CLR_2024 = CAISOPEIA / "data/processed/cb_clr_awards_2024.parquet"
VIRTUALS_2024 = DERIVED / "virtuals_hourly_2024.parquet"
MCE_2024 = DERIVED / "mce_hourly_2024.parquet"
NODAL = {y: DERIVED / f"nodal_clearing_{y}.parquet" for y in (2024, 2025)}
REPORT_2024 = DERIVED / "nodal_clearing_2024_reconciliation.json"
OUT = DERIVED / "bp1"
CHART = ROOT / "docs" / "img" / "bp1_05_offset_distribution.svg"
TOL = 0.1           # MW, as BP-03
BINS = np.linspace(0, 1, 11)
HUB_COUNTS = {"TH": 6, "DLAP": 4}


# --------------------------------------------------------------------------- 2024 build
def build_2024(con) -> dict:
    con.execute(f"""
        create or replace temp table xw as
        select pseudo_node_id as pnode, node_id as node, link_basis
        from read_parquet('{XW[2024]}')""")
    con.execute(f"""
        create or replace temp table lmp as
        select l."Time"::timestamp as ts_gmt, l.Location as node, l.LMP as da_lmp
        from read_parquet('{LMP_2024}') l
        where l.Location in (select node from xw where node is not null)""")
    parts = DERIVED / ".tmp" / "nodal_clearing_2024_parts"
    parts.mkdir(parents=True, exist_ok=True)
    clr = lambda p: (f"case when side = 'supply' and price <= {p} then mw "
                     f"when side = 'demand' and price >= {p} then mw else 0 end")
    for m in range(1, 13):
        lo, hi = f"2024-{m:02d}-01", (f"2024-{m + 1:02d}-01" if m < 12 else "2025-02-01")
        con.execute(f"""
            create or replace temp table cb as
            with b as (
              select v.psc, v.pnode, v.ts_gmt, v.side, v.mw, v.price, x.node, x.link_basis,
                     l.da_lmp, mc.mce
              from read_parquet('{VIRTUALS_2024}') v
              left join xw x using (pnode)
              left join lmp l on l.node = x.node and l.ts_gmt = v.ts_gmt
              left join read_parquet('{MCE_2024}') mc on mc.ts_gmt = v.ts_gmt
              where v.ts_gmt >= '{lo}' and v.ts_gmt < '{hi}')
            select *, case when da_lmp is not null then 'loc' else 'sys' end as basis,
                   {clr('coalesce(da_lmp, mce)')} as clr_loc, {clr('mce')} as clr_sys
            from b""")
        con.execute(f"""
            copy (
              select psc, pnode, any_value(node) node, ts_gmt, any_value(basis) basis,
                     any_value(link_basis) link_basis,
                     coalesce(sum(mw) filter (where side='supply'), 0) sub_supply_mw,
                     coalesce(sum(mw) filter (where side='demand'), 0) sub_demand_mw,
                     coalesce(sum(clr_loc) filter (where side='supply'), 0) clr_supply_mw,
                     coalesce(sum(clr_loc) filter (where side='demand'), 0) clr_demand_mw,
                     coalesce(sum(clr_loc) filter (where side='supply'), 0)
                       - coalesce(sum(clr_loc) filter (where side='demand'), 0) net_mw,
                     coalesce(sum(clr_sys) filter (where side='supply'), 0) clr_supply_sys_mw,
                     coalesce(sum(clr_sys) filter (where side='demand'), 0) clr_demand_sys_mw,
                     coalesce(sum(clr_sys) filter (where side='supply'), 0)
                       - coalesce(sum(clr_sys) filter (where side='demand'), 0) net_sys_mw
              from cb group by psc, pnode, ts_gmt
            ) to '{parts}/m{m:02d}.parquet' (format parquet, compression zstd)""")
        con.execute("drop table cb")
        print(f"2024 month {m:02d} written", flush=True)
    con.execute(f"copy (select * from read_parquet('{parts}/m*.parquet') order by ts_gmt, psc, pnode) "
                f"to '{NODAL[2024]}' (format parquet, compression zstd)")
    for f in parts.glob("m*.parquet"):
        f.unlink()
    rep = reconcile_2024(con)
    REPORT_2024.write_text(json.dumps(rep, indent=2, default=float) + "\n")
    return rep


def reconcile_2024(con) -> dict:
    """Estimated net per named node-hour against the published 2024 net award."""
    con.execute(f"""
        create or replace temp table rec as
        with est as (select node, ts_gmt, sum(net_mw) est, sum(net_sys_mw) est_sys
                     from read_parquet('{NODAL[2024]}') where basis = 'loc' group by all),
        pub as (select node_id node, interval_start_utc::timestamp ts_gmt, sum(net_mw) pub
                from read_parquet('{CLR_2024}') group by all)
        select coalesce(e.node, p.node) node, coalesce(e.ts_gmt, p.ts_gmt) ts_gmt,
               e.est, e.est_sys, coalesce(p.pub, 0) pub
        from est e full join pub p on e.node = p.node and e.ts_gmt = p.ts_gmt
        where coalesce(e.node, p.node) in
              (select distinct node from read_parquet('{NODAL[2024]}') where basis = 'loc')""")

    def stats(where: str = "true") -> dict:
        r = con.execute(f"""
            select count(*) n,
                   count(*) filter (where est is null) published_not_estimated,
                   count(*) filter (where pub = 0 and est <> 0) estimated_not_published,
                   avg((abs(coalesce(est, 0) - pub) <= {TOL})::int) within_tol_loc,
                   avg((abs(coalesce(est_sys, 0) - pub) <= {TOL})::int) within_tol_sys,
                   sum(abs(coalesce(est, 0) - pub)) / nullif(sum(abs(pub)), 0) rel_abs_err_loc,
                   sum(abs(coalesce(est_sys, 0) - pub)) / nullif(sum(abs(pub)), 0) rel_abs_err_sys,
                   corr(coalesce(est, 0), pub) r_loc, corr(coalesce(est_sys, 0), pub) r_sys
            from rec where {where}""").df().iloc[0]
        return {k: (None if v != v else float(v)) for k, v in r.items()}

    mix = con.execute(f"""
        select basis, coalesce(link_basis, 'none') link_basis,
               sum(sub_supply_mw + sub_demand_mw) sub_mwh,
               sum(clr_supply_mw + clr_demand_mw) clr_mwh, count(distinct pnode) pnodes
        from read_parquet('{NODAL[2024]}') group by all order by 1, 2""").df()
    return dict(
        built_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        crosswalk=str(XW[2024]), lmp=str(LMP_2024), published=str(CLR_2024),
        tolerance_mw=TOL, basis_mix=mix.round(1).to_dict("records"),
        named_node_hours=stats(),
        bp4_locations={n: stats(f"node = '{n}'")
                       for n in ("DLAP_PGAE-APND", "TH_NP15_GEN_ONPEAK-APND")},
        note="est = net cleared MW summed per real node-hour (supply positive); "
             "pub = published 2024 net cleared award from caisopeia's cb_clr_awards_2024.",
    )


# ------------------------------------------------------------------------ the shares
def hub_map(con, year: int) -> pd.DataFrame:
    """pnode -> 'hub' (TH_* or DLAP_*) or 'node'. Checks that all ten hubs/DLAPs are named."""
    xw = con.execute(f"select pseudo_node_id pnode, node_id from read_parquet('{XW[year]}')").df()
    is_th = xw.node_id.fillna("").str.startswith("TH_")
    is_dlap = xw.node_id.fillna("").str.startswith("DLAP_")
    got = {"TH": int(xw.loc[is_th, "node_id"].nunique()), "DLAP": int(xw.loc[is_dlap, "node_id"].nunique())}
    if got != HUB_COUNTS:
        raise SystemExit(f"{year}: crosswalk names {got} hub/DLAP locations, expected {HUB_COUNTS}")
    xw["cls"] = np.where(is_th | is_dlap, "hub", "node")
    return xw[["pnode", "cls"]]


def hourly_by_class(con, year: int) -> pd.DataFrame:
    """psc x hour x class: cleared supply and demand MW at the location price and at MCE."""
    con.register("hm", hub_map(con, year))
    return con.execute(f"""
        select n.psc, n.ts_gmt, coalesce(h.cls, 'node') cls,
               sum(clr_supply_mw) s, sum(clr_demand_mw) d,
               sum(clr_supply_sys_mw) s_sys, sum(clr_demand_sys_mw) d_sys
        from read_parquet('{NODAL[year]}') n left join hm h using (pnode)
        group by all""").df()


def participant_offsets(h: pd.DataFrame, s: str = "s", d: str = "d") -> pd.DataFrame:
    """Per psc: gross cleared MWh, offsetting share, and its split by location class.

    `h` has one row per (psc, ts_gmt, cls) with supply column `s` and demand column `d`.
    """
    w = h.pivot_table(index=["psc", "ts_gmt"], columns="cls", values=[s, d],
                      aggfunc="sum", fill_value=0.0)
    S = {c: w[(s, c)] if (s, c) in w else 0.0 for c in ("hub", "node")}
    D = {c: w[(d, c)] if (d, c) in w else 0.0 for c in ("hub", "node")}
    t = pd.DataFrame({
        "gross": S["hub"] + S["node"] + D["hub"] + D["node"],
        "gross_hub": S["hub"] + D["hub"],
        "off": 2 * np.minimum(S["hub"] + S["node"], D["hub"] + D["node"]),
        "off_hub": 2 * np.minimum(S["hub"], D["hub"]),
        "off_node": 2 * np.minimum(S["node"], D["node"]),
    }, index=w.index)
    p = t.groupby(level="psc").sum()
    p["off_across"] = p.off - p.off_hub - p.off_node
    p["off_share"] = p.off / p.gross.replace(0, np.nan)
    p["hub_gross_share"] = p.gross_hub / p.gross.replace(0, np.nan)
    for k in ("hub", "node", "across"):
        p[f"share_of_offset_{k}"] = p[f"off_{k}"] / p.off.replace(0, np.nan)
    return p.reset_index()


def histogram(p: pd.DataFrame) -> dict:
    d = p.dropna(subset=["off_share"])
    # The top bin is closed on the right (np.histogram), so 1.0 counts in 90-100 %.
    n, _ = np.histogram(d.off_share, BINS)
    w, _ = np.histogram(d.off_share, BINS, weights=d.gross)
    return {"participants": n.tolist(), "share_of_cleared_mwh": (100 * w / w.sum()).round(2).tolist()}


def summarise(p: pd.DataFrame) -> dict:
    d = p.dropna(subset=["off_share"])
    bal = d[d.off_share > 0.9]
    return {
        "participants": int(len(p)), "zero_gross": int(p.off_share.isna().sum()),
        "above_90pct": int(len(bal)), "above_99pct": int((d.off_share > 0.99).sum()),
        "below_10pct": int((d.off_share < 0.1).sum()),
        "gross_cleared_mwh": float(d.gross.sum()),
        "balanced_share_of_gross": float(bal.gross.sum() / d.gross.sum()),
        "market_offset_share": float(d.off.sum() / d.gross.sum()),
        "offset_split": {k: float(d[f"off_{k}"].sum() / d.off.sum()) for k in ("hub", "node", "across")},
        "balanced_offset_split": {k: float(bal[f"off_{k}"].sum() / bal.off.sum())
                                  for k in ("hub", "node", "across")},
        "hub_share_of_gross": float(d.gross_hub.sum() / d.gross.sum()),
        "hub_share_of_gross_balanced": float(bal.gross_hub.sum() / bal.gross.sum()),
        "hub_share_of_gross_others": float(d[d.off_share <= 0.9].gross_hub.sum()
                                           / d[d.off_share <= 0.9].gross.sum()),
        # Of the volume at one class, how much is offset within that class.
        "within_hub_offset_of_hub_gross": float(d.off_hub.sum() / d.gross_hub.sum()),
        "within_node_offset_of_node_gross": float(d.off_node.sum() / (d.gross - d.gross_hub).sum()),
        "balanced_by_book_kind": book_kinds(bal),
        "histogram": histogram(p),
    }


KIND_MIN = 0.8   # set before looking: a book is 'hub' or 'node' if >= 80 % of its offset is there


def book_kinds(bal: pd.DataFrame) -> dict:
    """Balanced books by where their offset sits: 'hub', 'node' (each >= KIND_MIN of the
    offset within that class) or 'mixed' (the rest, including offset across classes)."""
    kind = np.where(bal.share_of_offset_hub >= KIND_MIN, "hub",
                    np.where(bal.share_of_offset_node >= KIND_MIN, "node", "mixed"))
    g = bal.groupby(kind)
    return {k: {"participants": int(len(x)), "share_of_balanced_gross": float(x.gross.sum() / bal.gross.sum())}
            for k, x in g}


# ----------------------------------------------------------------------------- chart
def write_chart(h: dict, path: Path) -> None:
    """Two small multiples (participants; share of MWh), 2024 and 2025 bars side by side.

    Palette: categorical slots 1 and 2 of the dataviz reference palette (blue, orange),
    validated with its validate_palette.js; the legend and the end-bin labels carry
    identity, so colour never carries it alone."""
    W, H, L, R, T, PH, GAP = 760, 640, 64, 24, 92, 190, 78
    ink, muted, grid = "#191919", "#666666", "#e6e6e6"
    col = {2024: "#f47230", 2025: "#257de0"}
    bw = (W - L - R) / 10
    n24, n25 = (h[y]["loc"]["above_90pct"] for y in (2024, 2025))
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
           f'font-family="-apple-system,Segoe UI,Helvetica,Arial,sans-serif" role="img" '
           f'aria-label="Distribution of virtual participants by offsetting share, 2024 and 2025">',
           f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
           f'<text x="{L}" y="26" font-size="16" font-weight="600" fill="{ink}">'
           f'How much of each virtual participant\'s cleared volume offsets itself</text>',
           f'<text x="{L}" y="46" font-size="12" fill="{muted}">CAISO day-ahead, cleared at each '
           f'location\'s own price (system price where the location is unnamed).</text>',
           f'<text x="{L}" y="62" font-size="12" fill="{muted}">Offsetting = own supply matched by '
           f'own demand, same hour. Participants: {h[2024]["loc"]["participants"] - h[2024]["loc"]["zero_gross"]} '
           f'in 2024, {h[2025]["loc"]["participants"] - h[2025]["loc"]["zero_gross"]} in 2025.</text>']
    lx = L
    for y in (2024, 2025):
        out.append(f'<rect x="{lx}" y="74" width="12" height="12" rx="2" fill="{col[y]}"/>')
        out.append(f'<text x="{lx + 18}" y="84" font-size="12" fill="{ink}">{y}</text>')
        lx += 70

    def panel(top: float, key: str, title: str, fmt, vmax: float, step: float) -> None:
        base = top + PH
        out.append(f'<text x="{L}" y="{top - 10}" font-size="12" font-weight="600" fill="{ink}">{title}</text>')
        for g in np.arange(0, vmax + 1e-9, step):
            y = base - PH * g / vmax
            out.append(f'<line x1="{L}" x2="{W - R}" y1="{y:.1f}" y2="{y:.1f}" stroke="{grid}" stroke-width="1"/>')
            out.append(f'<text x="{L - 8}" y="{y + 4:.1f}" font-size="11" text-anchor="end" fill="{muted}">{fmt(g)}</text>')
        sub = (bw - 8) / 2
        for i in range(10):
            for j, yr in enumerate((2024, 2025)):
                v = h[yr]["loc"]["histogram"][key][i]
                hh = max(PH * v / vmax, 0.0)
                x = L + i * bw + 3 + j * (sub + 2)
                if hh >= 4:
                    out.append(f'<path d="M{x:.1f},{base:.1f} v{-(hh - 4):.1f} q0,-4 4,-4 h{sub - 8:.1f} '
                               f'q4,0 4,4 v{hh - 4:.1f} z" fill="{col[yr]}"><title>{yr}, '
                               f'{i * 10}–{i * 10 + 10}%: {fmt(v)}</title></path>')
                elif hh > 0:
                    out.append(f'<rect x="{x:.1f}" y="{base - hh:.1f}" width="{sub:.1f}" height="{hh:.1f}" '
                               f'fill="{col[yr]}"/>')
                if i in (0, 9):
                    out.append(f'<text x="{x + sub / 2:.1f}" y="{base - hh - 6:.1f}" font-size="11" '
                               f'font-weight="600" text-anchor="middle" fill="{ink}">{fmt(v)}</text>')
        out.append(f'<line x1="{L}" x2="{W - R}" y1="{base}" y2="{base}" stroke="{muted}" stroke-width="1"/>')
        for i in range(11):
            out.append(f'<text x="{L + i * bw:.1f}" y="{base + 16}" font-size="11" text-anchor="middle" '
                       f'fill="{muted}">{i * 10}%</text>')

    vmax_n = max(50, 10 * np.ceil(max(max(h[y]["loc"]["histogram"]["participants"]) for y in (2024, 2025)) / 10))
    panel(T + 22, "participants", "Number of participants", lambda v: f"{v:.0f}", vmax_n, 10)
    vmax_s = max(50, 10 * np.ceil(max(max(h[y]["loc"]["histogram"]["share_of_cleared_mwh"]) for y in (2024, 2025)) / 10))
    panel(T + 22 + PH + GAP, "share_of_cleared_mwh", "Share of the year's cleared virtual MWh",
          lambda v: f"{v:.0f}%", vmax_s, 10)
    out.append(f'<text x="{(L + W - R) / 2}" y="{H - 14}" font-size="12" text-anchor="middle" fill="{muted}">'
               f'Offsetting share of the participant\'s cleared volume (above 90 %: {n24} in 2024, {n25} in 2025)</text>')
    out.append("</svg>")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-2024-build", action="store_true")
    a = ap.parse_args()
    con = connect(threads=2, memory="4GB")
    if not a.skip_2024_build:
        rep = build_2024(con)
        print(json.dumps(rep["named_node_hours"], indent=2))
    OUT.mkdir(parents=True, exist_ok=True)
    frames, summ = [], {}
    for y in (2024, 2025):
        h = hourly_by_class(con, y)
        summ[y] = {}
        for basis, (s, d) in {"loc": ("s", "d"), "sys": ("s_sys", "d_sys")}.items():
            p = participant_offsets(h, s, d).assign(year=y, basis=basis)
            frames.append(p)
            summ[y][basis] = summarise(p)
        print(y, json.dumps({b: {k: v for k, v in summ[y][b].items() if k != "histogram"}
                             for b in summ[y]}, indent=1, default=float), flush=True)
    pp = pd.concat(frames, ignore_index=True)
    pp.to_parquet(OUT / "bp1_05_participants.parquet", index=False)
    # Participants crossing 90 % when the location price replaces MCE, per year.
    w = pp.pivot_table(index=["year", "psc"], columns="basis", values="off_share").reset_index()
    cross = {str(y): {"in_at_loc_only": sorted(int(x) for x in g.psc[(g["loc"] > 0.9) & ~(g["sys"] > 0.9)]),
                      "in_at_sys_only": sorted(int(x) for x in g.psc[(g["sys"] > 0.9) & ~(g["loc"] > 0.9)])}
             for y, g in w.groupby("year")}
    # Persistence: 2025's balanced participants, where they stood in 2024.
    loc = w.set_index(["year", "psc"])["loc"]
    b25 = set(loc.loc[2025][loc.loc[2025] > 0.9].index)
    in24 = loc.loc[2024]
    persist = {"balanced_2025": len(b25),
               "active_2024": int(sum(p in in24.dropna().index for p in b25)),
               "balanced_2024_too": int(sum(in24.get(p, np.nan) > 0.9 for p in b25))}
    out = {"built_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "years": {str(y): summ[y] for y in summ}, "crossing_90pct": cross,
           "persistence": persist}
    (OUT / "bp1_05_summary.json").write_text(json.dumps(out, indent=2, default=float) + "\n")
    print(json.dumps({"crossing_90pct": cross, "persistence": persist}, indent=1))
    write_chart(summ, CHART)
    print("wrote", CHART)


if __name__ == "__main__":
    main()
