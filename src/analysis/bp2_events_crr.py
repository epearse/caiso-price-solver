"""BP2-03 and BP2-04 (caisopeia #1880): V172906 around outage filings, and its one-sided
locations against CRR holdings.

Reads data/derived/bp2/location_hours_named.parquet (written by bp2_v172906.py, which
must run first) and caisopeia artifacts under $CAISOPEIA/data/processed:
cb_bid_node_crosswalk_2025, ptdo_outages, crr_fnm_apnodes and crr_net_positions_2025.

BP2-03, the event study
-----------------------
Timing. CAISO publishes the outage report for trade date T at about 08:30 PT on T+1
(caisopeia src/ptdo_ingest.py). Day-ahead bids for day D close at 10:00 PT on D-1. A
forced outage that starts on T before 10:00 PT and lasts into T+1 is therefore known to
its owner, and to CAISO's day-ahead model, when bids for D = T+1 are placed, and is not
yet in the public report. By the time bids for D+1 are placed, it is public.

Events. 2025 FORCED tickets whose first report day is T, with curtailment >= MIN_MW,
outage_start_exact in [T 00:00, T 10:00) PT and outage_end_exact after D 00:00 PT.

Locations. V172906's TOP_N largest individual named locations by cleared MWh (load
aggregation points and hubs excluded), with coordinates from node_locations.csv.

Nearby. Resource -> node via crr_fnm_apnodes; node -> coordinates via node_locations.csv,
falling back to the median of nodes sharing the substation prefix. Pairs within R km.

Statistics per location and Pacific day, each the mean over hours:
  rel_centre  centre minus the median centre over all V172906 locations that hour (strips
              the system price level)
  lean        centre minus the location's day-ahead LMP (>0: the bid buys)
  net         demand cleared minus supply cleared (>0: net buyer at day-ahead)
  spread      RT minus DA LMP (did the outage move the price the virtual settles on)
  da, centre  the day-ahead LMP and the raw centre, to separate a moved bid from a moved
              price: net cleared changes when either moves
Each is taken as the change from the mean of days D-8 .. D-2. A positive change in the
first three is the direction a supply loss near the location makes profitable.

Placebo. For each (location, D) event, the same change on PLACEBO_K days at the same
location with no event within R km from D-8 to D+1. The p-value is one-sided, from
N_PERM draws of one placebo per event.

BP2-04
------
Per location and TOU (on-peak: Pacific HE 7-22, Monday to Saturday, holidays not
removed), the cleared imbalance |s - d| / (s + d) and the months of the 12 when the net
cleared side is the year's side. "Persistently one-sided": imbalance >= ONE_SIDED, net
side constant in >= MIN_MONTHS of the months it cleared, cleared >= MIN_MWH. Joined to
crr_net_positions_2025, it reports the CRR MW that a virtual position of that sign helps
(net demand raises the DA price at the node, which pays CRRs sinking there; net supply
pays CRRs sourcing there) and the CRR MW it hurts, by month, with the share held by owners
that are also convergence bidders. No CRR holder is linked to V172906.

Outputs carry pnode ids and ticket ids, never plant or node names, except hubs and load
aggregation points (README anonymity policy).

Run:  CAISOPEIA=<checkout> .venv/bin/python src/analysis/bp2_events_crr.py
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import DERIVED, RAW  # noqa: E402

TARGET = 172906
CAISOPEIA = Path(os.environ.get("CAISOPEIA", Path.home() / "source/energy/caisopeia"))
P = CAISOPEIA / "data/processed"
OUT = DERIVED / "bp2"
AGG = r"^(DLAP_|TH_|SLAP_|ELAP_)"

MIN_MW, TOP_N, RADII, R = 50.0, 50, (10.0, 25.0, 50.0), 25.0
BASE = range(2, 9)                    # baseline days D-8 .. D-2
PLACEBO_K, N_PERM, SEED = 200, 2000, 1880
ONE_SIDED, MIN_MONTHS, MIN_MWH = 0.8, 10, 1000.0
TZ = "America/Los_Angeles"


# ---------------------------------------------------------------- geography

def haversine_km(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = (np.sin((lat2 - lat1) / 2) ** 2
         + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2)
    return 6371.0 * 2 * np.arcsin(np.sqrt(a))


def node_coords(loc: pd.DataFrame, nodes: pd.Series) -> pd.DataFrame:
    """lat/lon per node: exact match, else the median of nodes with its substation
    prefix (the token before the first underscore). `how` says which."""
    loc = loc.dropna(subset=["lat", "lon"])
    exact = loc.set_index("node_id")[["lat", "lon"]]
    sub = loc.assign(s=loc.node_id.str.split("_").str[0]).groupby("s")[["lat", "lon"]].median()
    out = pd.DataFrame({"node": nodes.values})
    out = out.join(exact, on="node")
    out["how"] = np.where(out.lat.notna(), "exact", None)
    miss = out.lat.isna()
    s = out.loc[miss, "node"].str.split("_").str[0]
    out.loc[miss, "lat"], out.loc[miss, "lon"] = s.map(sub.lat).values, s.map(sub.lon).values
    out.loc[miss & out.lat.notna(), "how"] = "substation"
    return out


# ---------------------------------------------------------------- BP2-03

def events(outages: pd.DataFrame) -> pd.DataFrame:
    """Qualifying tickets, one row each, with T and D as Pacific dates."""
    o = outages[(outages.outage_type == "FORCED") & (outages.curtailment_mw >= MIN_MW)].copy()
    o["t_day"] = pd.to_datetime(o.first_seen_trade_date).dt.normalize()
    o = o[o.t_day.dt.year == 2025]
    start = o.outage_start_exact.dt.tz_convert(TZ)
    end = o.outage_end_exact.dt.tz_convert(TZ)
    t0 = o.t_day.dt.tz_localize(TZ)
    keep = (start >= t0) & (start < t0 + pd.Timedelta(hours=10)) & (end > t0 + pd.Timedelta(days=1))
    o = o[keep].copy()
    o["D"] = (o.t_day + pd.Timedelta(days=1)).dt.date
    return o


def pairs_within(locs: pd.DataFrame, ev: pd.DataFrame, r: float) -> pd.DataFrame:
    """(event, location) pairs within r km, deduplicated to one row per (pnode, D)."""
    a = locs[["pnode", "lat", "lon"]].merge(ev[["outage_mrid", "D", "lat", "lon", "curtailment_mw"]],
                                            how="cross", suffixes=("", "_e"))
    a["km"] = haversine_km(a.lat, a.lon, a.lat_e, a.lon_e)
    a = a[a.km <= r]
    return (a.groupby(["pnode", "D"]).agg(n_tickets=("outage_mrid", "nunique"),
                                         mw=("curtailment_mw", "sum"), km=("km", "min"))
            .reset_index())


def placebo_test(ds: pd.DataFrame, pr: pd.DataFrame, cols, rng) -> dict:
    """Real mean change on D (and D+1) against placebo days at the same locations."""
    ds = ds.set_index(["pnode", "day"])
    pr = pr.assign(day=pd.to_datetime(pr.D))
    real = ds.reindex(pd.MultiIndex.from_frame(pr[["pnode", "day"]]))
    # days excluded from placebo draws: any event day at the location, and D-8..D+1 around it
    bad = {(p, d + pd.Timedelta(days=k)) for p, d in zip(pr.pnode, pr.day) for k in range(-8, 2)}
    out = {"events": int(len(pr))}
    draws = {}
    for p in pr.pnode.unique():
        days = [d for d in ds.loc[p].index if (p, d) not in bad] if p in ds.index.get_level_values(0) else []
        draws[p] = rng.choice(np.array(days, dtype="datetime64[ns]"),
                              size=min(PLACEBO_K, len(days)), replace=False) if days else np.array([])
    for c in cols:
        for pre, lab in (("d_", "D"), ("d1_", "D+1")):
            col = pre + c
            v = real[col].dropna()
            if v.empty:
                continue
            # placebo pool per event row
            pools = []
            for p in pr.pnode:
                idx = pd.MultiIndex.from_arrays([[p] * len(draws[p]), pd.to_datetime(draws[p])])
                pools.append(ds[col].reindex(idx).dropna().to_numpy())
            ok = [i for i, q in enumerate(pools) if len(q)]
            means = np.array([np.mean([pools[i][rng.integers(len(pools[i]))] for i in ok])
                              for _ in range(N_PERM)])
            pm = float(np.mean(np.concatenate([pools[i] for i in ok]))) if ok else np.nan
            out[f"{c}@{lab}"] = {"n": int(len(v)), "mean": float(v.mean()),
                                 "placebo_mean": pm, "abnormal": float(v.mean() - pm),
                                 "p_one_sided": float((means >= v.mean()).mean()),
                                 "p_two_sided": float(min(1, 2 * min((means >= v.mean()).mean(),
                                                                     (means <= v.mean()).mean())))}
    return out


def same_day_test(ds: pd.DataFrame, pr: pd.DataFrame, near_any: set, cols, rng) -> dict:
    """Second placebo: the same day D at V172906's other top locations with no placed
    event within the widest radius from D-8 to D+1. It holds the system's day fixed, so
    a stressed day that brings both outages and a different book everywhere cancels."""
    ds = ds.set_index(["pnode", "day"])
    locs = ds.index.get_level_values(0).unique()
    pr = pr.assign(day=pd.to_datetime(pr.D))
    real = ds.reindex(pd.MultiIndex.from_frame(pr[["pnode", "day"]]))
    ctrl = {}
    for d in pr.day.unique():
        far = [p for p in locs
               if not any((p, d + pd.Timedelta(days=k)) in near_any for k in range(-8, 2))]
        ctrl[d] = pd.MultiIndex.from_arrays([far, [d] * len(far)])
    out = {}
    for c in cols:
        for pre, lab in (("d_", "D"), ("d1_", "D+1")):
            col = pre + c
            v = real[col]
            pools = [ds[col].reindex(ctrl[d]).dropna().to_numpy() for d in pr.day]
            ok = [i for i, q in enumerate(pools) if len(q) and pd.notna(v.iloc[i])]
            if not ok:
                continue
            rv = v.iloc[ok].to_numpy()
            diff = rv - np.array([pools[i].mean() for i in ok])
            means = np.array([np.mean([pools[i][rng.integers(len(pools[i]))] for i in ok])
                              for _ in range(N_PERM)])
            out[f"{c}@{lab}"] = {"n": len(ok), "mean": float(rv.mean()),
                                 "same_day_control_mean": float(np.mean([pools[i].mean() for i in ok])),
                                 "abnormal": float(diff.mean()),
                                 "p_two_sided": float(min(1, 2 * min((means >= rv.mean()).mean(),
                                                                     (means <= rv.mean()).mean())))}
    return out


def run_events(lh: pd.DataFrame, x: pd.DataFrame) -> dict:
    rng = np.random.default_rng(SEED)
    loc = pd.read_csv(RAW / "node_locations.csv")
    ind = lh.merge(x, on="pnode")
    ind = ind[~ind.node_id.str.match(AGG)]
    top = (ind.assign(c=ind.s_clr + ind.d_clr).groupby(["pnode", "node_id"]).c.sum()
           .sort_values(ascending=False).head(TOP_N).reset_index())
    tc = node_coords(loc, top.node_id)
    top = pd.concat([top, tc[["lat", "lon", "how"]]], axis=1)

    o = pd.read_parquet(P / "ptdo_outages.parquet")
    ev = events(o)
    ap = pd.read_parquet(P / "crr_fnm_apnodes.parquet")[["resource_id", "apnode"]] \
        .drop_duplicates("resource_id")
    ev = ev.merge(ap, on="resource_id", how="left")
    ec = node_coords(loc, ev.apnode.fillna(ev.resource_id))
    ev = pd.concat([ev.reset_index(drop=True), ec[["lat", "lon", "how"]]], axis=1)
    placed = ev.dropna(subset=["lat"])

    ds = daily_stats(lh, top.pnode)

    res = {"events_qualifying": int(len(ev)), "events_placed": int(len(placed)),
           "event_resources": int(ev.resource_id.nunique()),
           "event_resources_placed": int(placed.resource_id.nunique()),
           "placed_how": placed["how"].value_counts().to_dict(),
           "top_locations": int(len(top)), "top_locations_placed": int(top.lat.notna().sum()),
           "top_share_of_individual_cleared_mwh":
               float(top.c.sum() / (ind.s_clr + ind.d_clr).sum()),
           "by_radius": {}}
    wide = pairs_within(top.dropna(subset=["lat"]), placed, max(RADII))
    near_any = {(p, pd.Timestamp(d)) for p, d in zip(wide.pnode, wide.D)}
    for r in RADII:
        pr = pairs_within(top.dropna(subset=["lat"]), placed, r)
        pr.to_parquet(OUT / f"events_pairs_{int(r)}km.parquet", index=False)
        res["by_radius"][f"{int(r)}km"] = {
            "locations_with_events": int(pr.pnode.nunique()),
            **placebo_test(ds, pr, ["rel_centre", "lean", "net", "spread", "da", "centre"], rng),
            "same_day": same_day_test(ds, pr, near_any,
                                      ["rel_centre", "lean", "net", "spread", "da", "centre"], rng)}
    return res


def daily_stats(lh: pd.DataFrame, keep) -> pd.DataFrame:
    """Per (pnode in `keep`, Pacific day): rel_centre, lean, net, spread means, and their
    changes on D and D+1. rel_centre subtracts the hour's median centre over ALL of
    V172906's locations, not only those kept."""
    med = lh.groupby("ts_gmt").centre.median()
    h = lh[lh.pnode.isin(keep)].copy()
    h["rel_centre"] = h.centre - h.ts_gmt.map(med)
    h["lean"] = h.centre - h.da
    h["net"] = h.d_clr - h.s_clr
    h["spread"] = h.rt - h.da
    h["day"] = pd.to_datetime(h.day_pt)
    d = h.groupby(["pnode", "day"])[["rel_centre", "lean", "net", "spread", "da", "centre"]].mean()
    return _changes(d)


def _changes(d: pd.DataFrame) -> pd.DataFrame:
    """Change of day D (`d_`) and of day D+1 (`d1_`) from the mean of days D-8 .. D-2.
    D+1 uses D's baseline, not its own: its own would include T, the day the outage
    began. Missing baseline days are skipped."""
    full = []
    for p, g in d.groupby(level=0):
        g = g.droplevel(0).asfreq("D")
        cnt = sum(g.shift(k).notna().astype(int) for k in BASE)
        base = sum(g.shift(k).fillna(0) for k in BASE) / cnt.replace(0, np.nan)
        chg = (g - base).add_prefix("d_")
        chg1 = (g.shift(-1) - base).add_prefix("d1_")
        full.append(pd.concat([g, chg, chg1], axis=1).assign(pnode=p))
    out = pd.concat(full)
    out.index.name = "day"
    return out.reset_index()


# ---------------------------------------------------------------- BP2-04

def on_peak(ts_gmt: pd.Series) -> pd.Series:
    """CAISO on-peak: hour ending 7-22 Pacific, Monday-Saturday (holidays not removed)."""
    t = ts_gmt.dt.tz_localize("UTC").dt.tz_convert(TZ)
    he = t.dt.hour + 1
    return (he >= 7) & (he <= 22) & (t.dt.day_of_week <= 5)


def one_sided(lh: pd.DataFrame) -> pd.DataFrame:
    """Per (pnode, tou): cleared MWh by side, imbalance, months on the year's side."""
    h = lh[["pnode", "ts_gmt", "month_pt", "s_clr", "d_clr"]].copy()
    h["tou"] = np.where(on_peak(h.ts_gmt), "ON", "OFF")
    m = h.groupby(["pnode", "tou", "month_pt"])[["s_clr", "d_clr"]].sum()
    m["net"] = m.d_clr - m.s_clr
    y = m.groupby(level=[0, 1])[["s_clr", "d_clr", "net"]].sum()
    y["cleared"] = y.s_clr + y.d_clr
    y["imbalance"] = (y.net.abs() / y.cleared).where(y.cleared > 0)
    y["side"] = np.sign(y.net)
    mm = m.join(y.side, on=["pnode", "tou"])
    act = mm[(mm.s_clr + mm.d_clr) > 0]
    y["months_cleared"] = act.groupby(level=[0, 1]).size()
    y["months_on_side"] = (np.sign(act.net) == act.side).groupby(level=[0, 1]).sum()
    y["persistent"] = ((y.imbalance >= ONE_SIDED) & (y.months_on_side >= MIN_MONTHS)
                       & (y.cleared >= MIN_MWH))
    return y.reset_index()


def crr_node(node: str) -> tuple[str, str | None]:
    """Virtual location -> (CRR node, TOU it is exposed in), per BP-06 section 3."""
    for hub in ("NP15", "SP15", "ZP26"):
        for tag, tou in (("ONPEAK", "ON"), ("OFFPEAK", "OFF")):
            if node == f"TH_{hub}_GEN_{tag}-APND":
                return f"TH_{hub}_GEN-APND", tou
    return node, None


def run_crr(lh: pd.DataFrame, x: pd.DataFrame) -> dict:
    y = one_sided(lh).merge(x, on="pnode")
    y.drop(columns="node_id").to_parquet(OUT / "one_sided_locations.parquet", index=False)
    pers = y[y.persistent].copy()
    cn = [crr_node(n) for n in pers.node_id]
    pers["crr_node"] = [c[0] for c in cn]
    pers["hub_tou"] = [c[1] for c in cn]
    # hub locations trade one TOU by construction: keep only the matching TOU row
    pers = pers[pers.hub_tou.isna() | (pers.hub_tou == pers.tou)]

    net = pd.read_parquet(P / "crr_net_positions_2025.parquet")
    net = net[net.month.str.startswith("2025")]
    pos = net.net_mw > 0
    c = pd.DataFrame({
        "month": net.month, "tou": net.tou, "owner_code": net.owner_code,
        "source": np.where(pos, net.node_a, net.node_b),
        "sink": np.where(pos, net.node_b, net.node_a),
        "mw": net.net_mw.abs()})
    holders = pd.read_parquet(P / "crr_holdings_2025.parquet",
                              columns=["owner_code", "owner_is_convergence_bidder"]) \
        .drop_duplicates("owner_code").set_index("owner_code").owner_is_convergence_bidder
    c["cb_owner"] = c.owner_code.map(holders).fillna(False).astype(bool)

    rows = []
    for r in pers.itertuples():
        g = c[c.tou == r.tou]
        sink = g[g.sink == r.crr_node].groupby("month").agg(mw=("mw", "sum"))
        src = g[g.source == r.crr_node].groupby("month").agg(mw=("mw", "sum"))
        cb_sink = g[(g.sink == r.crr_node) & g.cb_owner].groupby("month").mw.sum()
        cb_src = g[(g.source == r.crr_node) & g.cb_owner].groupby("month").mw.sum()
        helped, hurt = (sink, src) if r.side > 0 else (src, sink)
        cb_helped = cb_sink if r.side > 0 else cb_src
        rows.append({
            "pnode": r.pnode, "tou": r.tou,
            "label": r.node_id if pd.Series([r.node_id]).str.match(AGG).iloc[0] else None,
            "side": "net demand" if r.side > 0 else "net supply",
            "cleared_mwh": r.cleared, "imbalance": r.imbalance,
            "months_on_side": int(r.months_on_side),
            "crr_mw_helped_mean": float(helped.mw.mean()) if len(helped) else 0.0,
            "crr_mw_hurt_mean": float(hurt.mw.mean()) if len(hurt) else 0.0,
            "crr_mw_helped_cb_owner_mean": float(cb_helped.mean()) if len(cb_helped) else 0.0,
            "crr_months_helped": int(len(helped))})
    t = pd.DataFrame(rows)
    t.to_parquet(OUT / "one_sided_crr_exposure.parquet", index=False)

    # base rate: mean monthly CRR MW sourcing at and sinking at EVERY individual location
    # V172906 cleared at, by TOU. A generator node is usually a CRR source, so "helped"
    # for net supply there is structural unless it exceeds this.
    ind = y[~y.node_id.str.match(AGG)].copy()
    src_m = c.groupby(["source", "tou", "month"]).mw.sum().groupby(level=[0, 1]).mean()
    snk_m = c.groupby(["sink", "tou", "month"]).mw.sum().groupby(level=[0, 1]).mean()
    ind["src_mw"] = [src_m.get((n, u), 0.0) for n, u in zip(ind.node_id, ind.tou)]
    ind["snk_mw"] = [snk_m.get((n, u), 0.0) for n, u in zip(ind.node_id, ind.tou)]
    ind["any_crr"] = (ind.src_mw + ind.snk_mw) > 0
    base = {}
    for lab, g in (("persistent", ind[ind.persistent]), ("other", ind[~ind.persistent])):
        base[lab] = {"rows": int(len(g)), "share_with_any_crr": float(g.any_crr.mean()),
                     "median_source_mw": float(g.src_mw.median()),
                     "median_sink_mw": float(g.snk_mw.median()),
                     "share_source_exceeds_sink":
                         float((g.src_mw > g.snk_mw)[g.any_crr].mean()) if g.any_crr.any() else None}
    named = y.cleared.sum()
    return {
        "location_tou_rows": int(len(y)),
        "persistent_rows": int(len(t)),
        "persistent_locations": int(t.pnode.nunique()) if len(t) else 0,
        "persistent_share_of_cleared_mwh": float(t.cleared_mwh.sum() / named) if len(t) else 0.0,
        "by_side": t.side.value_counts().to_dict() if len(t) else {},
        "with_any_crr_helped": int((t.crr_mw_helped_mean > 0).sum()) if len(t) else 0,
        "helped_mw_total_mean": float(t.crr_mw_helped_mean.sum()) if len(t) else 0.0,
        "hurt_mw_total_mean": float(t.crr_mw_hurt_mean.sum()) if len(t) else 0.0,
        "helped_cb_owner_mw_total_mean": float(t.crr_mw_helped_cb_owner_mean.sum()) if len(t) else 0.0,
        "base_rate_individual": base,
        "aggregates": t[t.label.notna()].drop(columns="pnode").to_dict(orient="records")
        if len(t) else [],
        "top_by_helped": t.sort_values("crr_mw_helped_mean", ascending=False).head(15)
        .drop(columns="label").to_dict(orient="records") if len(t) else [],
    }


def main() -> None:
    lh = pd.read_parquet(OUT / "location_hours_named.parquet",
                         filters=[("psc", "==", TARGET)])
    x = pd.read_parquet(P / "cb_bid_node_crosswalk_2025.parquet",
                        columns=["pseudo_node_id", "node_id"]).dropna() \
        .rename(columns={"pseudo_node_id": "pnode"})
    res = {"inputs": {"caisopeia": str(CAISOPEIA), "min_mw": MIN_MW, "top_n": TOP_N,
                      "radii_km": list(RADII), "placebo_k": PLACEBO_K, "n_perm": N_PERM,
                      "seed": SEED, "one_sided": ONE_SIDED, "min_months": MIN_MONTHS,
                      "min_mwh": MIN_MWH}}
    res["events"] = run_events(lh, x)
    res["crr"] = run_crr(lh, x)
    (OUT / "bp2_events_crr.json").write_text(json.dumps(res, indent=1, default=str))
    print(json.dumps(res, indent=1, default=str))


if __name__ == "__main__":
    main()
