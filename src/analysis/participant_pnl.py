"""BP-04 (caisopeia #1878): virtual profit and loss by participant, location, month and
price component, 2025, reconciled to DMM's published total before bid cost recovery.

A cleared virtual supply of q MW at location n in hour h earns q * (DA_n,h - RT_n,h); a
cleared virtual demand earns q * (RT_n,h - DA_n,h) (CAISO tariff 11.3; RT is the FMM
price). With BP-01's spread_k = DA_k - RT_k for k in lmp, mce, mcc, mcl:

    supply P&L_k = clr_supply_mw * spread_k        demand P&L_k = -clr_demand_mw * spread_k

Inputs (read-only):
  BP-03  data/derived/nodal_clearing_2025.parquet  participant x pseudo node x hour,
         cleared MW per side at each location's own price ('loc'); the 96 unnamed pseudo
         nodes carry the system-price version ('sys') and no location.
  BP-01  data/derived/da_rt_spread_2025/month=MM.parquet

Unnamed nodes have no location price. The energy component (MCE) is the same at every
node in an hour, so they are priced on MCE alone and flagged: their congestion and loss
components are unknown, not zero, and their LMP P&L is left null.

Per-side P&L is not identifiable from published awards (caisopeia #1095: each side's
feasible interval is $1,504 M wide in 2024); it rests on BP-03's reconstruction, whose
error is carried into the summary from nodal_clearing_2025_reconciliation.json.

Reference (rule set before the run, 2026-12-10): DMM, 2025 Annual Report on Market Issues
and Performance (June 2026), Table 14.1, p. 286 -- before BCR, virtual supply +$92.65 M,
virtual demand -$12.12 M, net +$80.53 M; $21.98 M BCR; +$58.55 M after. The market net
before BCR passes if within +/-10 % of +$80.53 M.

Tails (rule set before the run; persistence, not a ranking by profit):
  active month   any cleared MWh in the Pacific month
  sustained loss >= 6 active months, net P&L < 0 in >= 75 % of them, annual net < 0
  sustained gain >= 6 active months, net P&L > 0 in >= 75 % of them, annual net > 0
  Applied per participant, and per participant x location with >= 10,000 MWh cleared.
  Sustained losses are the signature of a position paid for elsewhere; sustained gains of
  an information or price-setting advantage. Neither is a finding, and the absence of
  either clears no one.

Locations stay masked numbers except hubs and load points (BP-07); participant codes are
the feed's pseudonyms.

Run:  .venv/bin/python src/analysis/participant_pnl.py      (DuckDB, 2 threads, 3 GB cap)
Outputs (data/derived/bp4_pnl, gitignored):
  pnl_participant_location_month_2025.parquet   psc x pnode x month, by side and component
  pnl_participant_month_2025.parquet            psc x month
  pnl_participants_2025.parquet                 psc: annual totals, months, tail flags
  pnl_location_tails_2025.parquet               psc x pnode rows meeting a tail rule
  pnl_summary_2025.json                         reconciliation and tail counts
"""
from __future__ import annotations

import json
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DERIVED = ROOT / "data" / "derived"
CLEARING = DERIVED / "nodal_clearing_2025.parquet"
CLEARING_REC = DERIVED / "nodal_clearing_2025_reconciliation.json"
SPREAD = DERIVED / "da_rt_spread_2025"
OUT = DERIVED / "bp4_pnl"

COMPONENTS = ("lmp", "mce", "mcc", "mcl")
DMM_SUPPLY, DMM_DEMAND, DMM_BCR = 92.65e6, -12.12e6, 21.98e6
DMM_NET = DMM_SUPPLY + DMM_DEMAND
TOLERANCE = 0.10
MIN_MONTHS, PERSIST, LOC_MIN_MWH = 6, 0.75, 10_000.0


# ---------------------------------------------------------------- pure rules

def side_pnl(clr_supply: np.ndarray, clr_demand: np.ndarray,
             spread: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Supply earns DA - RT, demand earns RT - DA, per MW cleared."""
    return clr_supply * spread, -clr_demand * spread


def tail(months_active: int, months_neg: int, months_pos: int, total: float) -> str:
    """'sustained loss', 'sustained gain' or '' under the persistence rule."""
    if months_active < MIN_MONTHS:
        return ""
    if total < 0 and months_neg >= PERSIST * months_active:
        return "sustained loss"
    if total > 0 and months_pos >= PERSIST * months_active:
        return "sustained gain"
    return ""


def within(value: float, reference: float, tol: float = TOLERANCE) -> bool:
    return abs(value - reference) <= tol * abs(reference)


# ---------------------------------------------------------------- build

def build(con) -> pd.DataFrame:
    """psc x pnode x month: cleared MWh and P&L by side and component."""
    month = "strftime(timezone('America/Los_Angeles', timezone('UTC', c.ts_gmt)), '%Y-%m')"
    sel = []
    for k in COMPONENTS:
        # unnamed nodes: MCE from the hour's system spread, other components unknown
        src = f"s.spread_{k}" if k != "mce" else "coalesce(s.spread_mce, m.spread_mce)"
        sel.append(f"sum(c.clr_supply_mw * {src}) sup_{k}")
        sel.append(f"sum(-c.clr_demand_mw * {src}) dem_{k}")
    con.sql(f"""create table sp as select ts_gmt, node, spread_lmp, spread_mce, spread_mcc,
                spread_mcl from '{SPREAD}/*.parquet'""")
    con.sql("""create table mce as select ts_gmt, any_value(spread_mce) spread_mce
               from sp group by 1""")
    return con.sql(f"""
        select c.psc, c.pnode, any_value(c.node) node, any_value(c.basis) basis,
               {month} as "month",
               sum(c.clr_supply_mw) clr_supply_mwh, sum(c.clr_demand_mw) clr_demand_mwh,
               sum(case when s.node is null and c.node is not null
                        then c.clr_supply_mw + c.clr_demand_mw else 0 end) unpriced_named_mwh,
               {", ".join(sel)}
        from '{CLEARING}' c
        left join sp s on s.node = c.node and s.ts_gmt = c.ts_gmt
        left join mce m on m.ts_gmt = c.ts_gmt
        where c.clr_supply_mw > 0 or c.clr_demand_mw > 0
        group by c.psc, c.pnode, {month}""").df()


def participant_table(plm: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    pm = plm.groupby(["psc", "month"], as_index=False)[
        ["clr_supply_mwh", "clr_demand_mwh", "net_lmp", "net_mce", "sup_lmp", "dem_lmp"]].sum(
        min_count=1)
    g = pm.groupby("psc")
    pp = pd.DataFrame({
        "clr_mwh": g.clr_supply_mwh.sum() + g.clr_demand_mwh.sum(),
        "pnl_lmp": g.net_lmp.sum(), "pnl_supply_lmp": g.sup_lmp.sum(),
        "pnl_demand_lmp": g.dem_lmp.sum(), "pnl_mce": g.net_mce.sum(),
        "months_active": g.month.nunique(),
        "months_neg": g.net_lmp.apply(lambda s: int((s < 0).sum())),
        "months_pos": g.net_lmp.apply(lambda s: int((s > 0).sum())),
    }).reset_index()
    pp["pnl_per_mwh"] = pp.pnl_lmp / pp.clr_mwh
    pp["tail_flag"] = [tail(a, n, p, t) for a, n, p, t in
                  zip(pp.months_active, pp.months_neg, pp.months_pos, pp.pnl_lmp)]
    return pm, pp


def location_tails(plm: pd.DataFrame) -> pd.DataFrame:
    named = plm[plm.basis == "loc"]
    g = named.groupby(["psc", "pnode"])
    lt = pd.DataFrame({
        "node_type_hint": g.node.first(),
        "clr_mwh": g.clr_supply_mwh.sum() + g.clr_demand_mwh.sum(),
        "pnl_lmp": g.net_lmp.sum(), "pnl_mcc": g.net_mcc.sum(),
        "months_active": g.month.nunique(),
        "months_neg": g.net_lmp.apply(lambda s: int((s < 0).sum())),
        "months_pos": g.net_lmp.apply(lambda s: int((s > 0).sum())),
    }).reset_index()
    lt = lt[lt.clr_mwh >= LOC_MIN_MWH].copy()
    lt["pnl_per_mwh"] = lt.pnl_lmp / lt.clr_mwh
    lt["tail_flag"] = [tail(a, n, p, t) for a, n, p, t in
                  zip(lt.months_active, lt.months_neg, lt.months_pos, lt.pnl_lmp)]
    return lt[lt.tail_flag != ""].drop(columns="node_type_hint")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.sql("set threads=2; set memory_limit='3GB'")
    plm = build(con)
    for k in COMPONENTS:
        plm[f"net_{k}"] = plm[f"sup_{k}"] + plm[f"dem_{k}"]
    named = plm.basis == "loc"
    for k in ("lmp", "mcc", "mcl"):      # unknown, not zero, at unnamed nodes
        for c in (f"sup_{k}", f"dem_{k}", f"net_{k}"):
            plm.loc[~named, c] = np.nan
    pm, pp = participant_table(plm)
    lt = location_tails(plm)

    sup_named, dem_named = plm.loc[named, "sup_lmp"].sum(), plm.loc[named, "dem_lmp"].sum()
    sup_un, dem_un = plm.loc[~named, "sup_mce"].sum(), plm.loc[~named, "dem_mce"].sum()
    net = sup_named + dem_named + sup_un + dem_un
    comp = {k: float(plm.loc[named, f"net_{k}"].sum()) for k in COMPONENTS}
    rec = json.loads(CLEARING_REC.read_text()) if CLEARING_REC.exists() else {}
    summ = {
        "reference": {"source": "DMM 2025 Annual Report, Table 14.1, p. 286 (before BCR)",
                      "supply": DMM_SUPPLY, "demand": DMM_DEMAND, "net": DMM_NET,
                      "bcr": DMM_BCR, "tolerance": TOLERANCE},
        "estimate": {"supply": float(sup_named + sup_un), "demand": float(dem_named + dem_un),
                     "net": float(net),
                     "named_nodes_lmp": {"supply": float(sup_named), "demand": float(dem_named)},
                     "unnamed_nodes_mce_only": {"supply": float(sup_un), "demand": float(dem_un)},
                     "named_nodes_by_component": comp},
        "ratio_to_dmm": {"net": float(net / DMM_NET),
                         "supply": float((sup_named + sup_un) / DMM_SUPPLY),
                         "demand": float((dem_named + dem_un) / DMM_DEMAND)},
        "net_within_tolerance": bool(within(net, DMM_NET)),
        "cleared_mwh": {"named": float((plm.clr_supply_mwh + plm.clr_demand_mwh)[named].sum()),
                        "unnamed": float((plm.clr_supply_mwh + plm.clr_demand_mwh)[~named].sum()),
                        "named_unpriced": float(plm.unpriced_named_mwh.sum())},
        "bp03_reconciliation": rec.get("named_node_hours", {}),
        "participants": int(len(pp)),
        "participant_tails": pp.tail_flag.replace("", "none").value_counts().to_dict(),
        "location_tail_rows": lt.tail_flag.value_counts().to_dict(),
        "location_tail_participants": lt.groupby("tail_flag").psc.nunique().to_dict(),
        "rules": {"min_months": MIN_MONTHS, "persist": PERSIST, "loc_min_mwh": LOC_MIN_MWH},
    }
    plm.to_parquet(OUT / "pnl_participant_location_month_2025.parquet", index=False)
    pm.to_parquet(OUT / "pnl_participant_month_2025.parquet", index=False)
    pp.to_parquet(OUT / "pnl_participants_2025.parquet", index=False)
    lt.to_parquet(OUT / "pnl_location_tails_2025.parquet", index=False)
    (OUT / "pnl_summary_2025.json").write_text(json.dumps(summ, indent=1, default=str))
    print(json.dumps({k: v for k, v in summ.items() if k != "bp03_reconciliation"},
                     indent=1, default=str))
    pd.set_option("display.width", 220)
    for t in ("sustained loss", "sustained gain"):
        x = pp[pp.tail_flag == t].assign(persist=lambda d: np.where(
            d.pnl_lmp < 0, d.months_neg, d.months_pos) / d.months_active)
        print(f"\n{t}: {len(x)}")
        print(x.sort_values(["persist", "pnl_lmp"], ascending=[False, t == "sustained loss"])
              [["psc", "clr_mwh", "pnl_lmp", "pnl_supply_lmp", "pnl_demand_lmp", "pnl_per_mwh",
                "months_active", "months_neg", "months_pos"]].round(2).to_string(index=False))


if __name__ == "__main__":
    main()
