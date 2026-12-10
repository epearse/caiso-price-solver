"""BP1-04 (caisopeia #1879): is exact balance chosen to avoid charges? 2025.

Rule fixed before the run (2026-12-10, alt03 session).

The charge. BP-08 (caisopeia #1878, `src/bp08_bcr_offsetting.py`) models CAISO's RUC
bid-cost uplift on net virtual supply (tariff 11.8.6.5.3.1(v), Feb 5 2025 version): per
Scheduling Coordinator and hour, netted across every location, a positive net virtual
supply x = max(0, S - D) carries the obligation x * N / P, where N = max(0, system net
virtual supply) and P = sum over SCs of their positive net. DMM's $21.98 M is spread at a
flat $1.92 per MWh of obligation. `avoided_usd` is the charge the SC's own demand leg
netted away, one SC at a time.

Part A: avoided charge against trading profit, per participant.
  profit    BP-04 `pnl_participants_2025.parquet` `pnl_lmp`: named-location LMP P&L
            before any uplift (location-price clearing, BP-03).
  avoided   BP-08 `avoided_usd` (system-price clearing estimate, as BP-09). The headline.
  Statement `avoided exceeds profit` iff avoided_usd > pnl_lmp. Robustness, both
            reported beside it and neither changing the statement's rule:
              x 2.39/1.92  BP-08's rate if calibrated to the published system net
              leg removed  BP-08's `avoided_leg_removed_usd` sensitivity
            A statement that holds under all three is `robust`; otherwise `rate-sensitive`.
  Reported for every balanced participant (offsetting share > 0.9 at location prices,
  BP1-05), with those above 0.99 marked: the issue names V622161 and V188821.

Part B: does balance tighten on days when the charge is high?
  Per participant i and hour h, S_ih and D_ih are cleared virtual supply and demand summed
  over all locations (BP-03, location price): the netting unit of the tariff.
  Exposure  u_id = sum_h max(0, S - D) / sum_h S over Pacific day d: the share of the
            day's supply left un-netted, i.e. the part that is charged. Tighter balance
            means lower u.
  Intensity c_id = sum_h N_-i / sum_h P_-i, the obligation per MWh of positive net supply
            set by everyone else: N_-i = max(0, sum_j(S - D) - (S_i - D_i)) and
            P_-i = P - max(0, S_i - D_i), from the same BP-03 clearing over all
            participants. Leaving i out keeps i's own position from entering both sides.
            The uplift RATE is not published by hour or day (BP-08), so c measures the
            allocation, not the dollar rate; a day of high RUC cost with ordinary N/P is
            invisible here.
  Statistic rho_i = Spearman correlation of u_id and c_id over days with S_id > 0.
  Null      c permuted among days within the same calendar month (removes the seasonal
            co-movement of both), 2,000 draws; one-sided for rho < 0;
            p = (1 + #{null <= obs}) / (1 + 2000). Checked at a second seed.
  Call      `tightens when charge is high` iff rho < 0 and p < 0.05 at both seeds;
            `no association detected` otherwise. Neither is a finding of intent: a
            balanced book is also the natural shape of a spread trade (BP-08, BP-09).
  Secondary c lagged one day (the prior day's intensity), same test, reported only.
  Participants with fewer than 30 such days are `thin`; a participant whose u is the same
  every day (never net long) is `untestable: exposure constant`.
  Note: the within-month null keeps the between-month association, so it is not centred
  on 0, and p can fall below 0.05 with rho > 0. The call needs both, as fixed above.

Outputs (data/derived/bp1/, gitignored):
  bp1_04_participants_2025.parquet   psc: part A and part B
  bp1_04_days_2025.parquet           psc x day: S, D, net supply, u, c
  bp1_04_summary_2025.json

Participant codes are the feed's pseudonyms. Nothing is `cleared`.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DERIVED = ROOT / "data" / "derived"
CLEARING = DERIVED / "nodal_clearing_2025.parquet"
BP1_05 = DERIVED / "bp1" / "bp1_05_participants.parquet"
BP4 = DERIVED / "bp4_pnl" / "pnl_participants_2025.parquet"
CAISOPEIA = Path(os.environ.get("CAISOPEIA", Path.home() / "source/energy/caisopeia"))
BP08 = CAISOPEIA / "data/processed/bp08_bcr_offset_2025.parquet"
OUT = DERIVED / "bp1"

BALANCED, EXACT = 0.9, 0.99
RATE_FLAT, RATE_PUBLISHED_NET = 1.918796, 2.39
N_PERM, ALPHA, SEEDS = 2000, 0.05, (1879, 7)
MIN_DAYS = 30


# ---------------------------------------------------------------- pure rules

def statement(profit: float, avoided: float, avoided_pub: float, avoided_leg: float) -> tuple[str, str]:
    base = avoided > profit
    alts = [avoided_pub > profit, avoided_leg > profit]
    s = "avoided exceeds profit" if base else "profit exceeds avoided"
    return s, ("robust" if all(a == base for a in alts) else "rate-sensitive")


def spearman(x: np.ndarray, y: np.ndarray) -> float:
    rx, ry = pd.Series(x).rank().to_numpy(), pd.Series(y).rank().to_numpy()
    if rx.std() == 0 or ry.std() == 0:
        return float("nan")
    return float(np.corrcoef(rx, ry)[0, 1])


def within_month_perm(u: np.ndarray, c: np.ndarray, month: np.ndarray,
                      n_perm: int = N_PERM, seed: int = 1879) -> tuple[float, float]:
    """rho(u, c) and one-sided p for rho < 0, c shuffled within month."""
    obs = spearman(u, c)
    if np.isnan(obs):
        return obs, float("nan")
    rng = np.random.default_rng(seed)
    ru = pd.Series(u).rank().to_numpy()
    rc = pd.Series(c).rank().to_numpy()
    groups = [np.flatnonzero(month == m) for m in np.unique(month)]
    null = np.empty(n_perm)
    for k in range(n_perm):
        rcp = rc.copy()
        for g in groups:
            rcp[g] = rc[rng.permutation(g)]
        null[k] = np.corrcoef(ru, rcp)[0, 1]
    return obs, (1 + int((null <= obs).sum())) / (1 + n_perm)


def leave_one_out(sys_net: np.ndarray, sys_pos: np.ndarray, s: np.ndarray, d: np.ndarray
                  ) -> tuple[np.ndarray, np.ndarray]:
    """(N_-i, P_-i) per hour."""
    own = s - d
    return np.maximum(0.0, sys_net - own), sys_pos - np.maximum(0.0, own)


# ---------------------------------------------------------------- build

def hourly(con) -> pd.DataFrame:
    return con.sql(f"""
        select psc, ts_gmt,
               strftime(timezone('America/Los_Angeles', timezone('UTC', ts_gmt)), '%Y-%m-%d') as day,
               sum(clr_supply_mw) s, sum(clr_demand_mw) d
        from '{CLEARING}' where clr_supply_mw > 0 or clr_demand_mw > 0
        group by psc, ts_gmt""").df()


def days_table(h: pd.DataFrame, bal: set[int]) -> pd.DataFrame:
    h = h.assign(net=h.s - h.d)
    sysh = h.groupby("ts_gmt").agg(sys_net=("net", "sum"),
                                   sys_pos=("net", lambda x: x.clip(lower=0).sum())).reset_index()
    b = h[h.psc.isin(bal)].merge(sysh, on="ts_gmt", how="left")
    n_o, p_o = leave_one_out(b.sys_net.to_numpy(), b.sys_pos.to_numpy(), b.s.to_numpy(), b.d.to_numpy())
    b = b.assign(n_other=n_o, p_other=p_o, net_vs=b.net.clip(lower=0))
    dd = b.groupby(["psc", "day"], as_index=False).agg(
        s=("s", "sum"), d=("d", "sum"), net_vs=("net_vs", "sum"),
        n_other=("n_other", "sum"), p_other=("p_other", "sum"), hours=("ts_gmt", "size"))
    dd["u"] = dd.net_vs / dd.s.where(dd.s > 0)
    dd["c"] = dd.n_other / dd.p_other.where(dd.p_other > 0)
    dd["month"] = dd.day.str[:7]
    dd = dd.sort_values(["psc", "day"]).reset_index(drop=True)
    # prior calendar day's intensity (NaN when the participant was not active the day before)
    prev = pd.to_datetime(dd.day) - pd.Timedelta(days=1)
    key = dd.set_index(["psc", "day"]).c
    dd["c_lag"] = key.reindex(list(zip(dd.psc, prev.dt.strftime("%Y-%m-%d")))).to_numpy()
    return dd


def part_b(dd: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for psc, g in dd[dd.s > 0].groupby("psc"):
        g = g.dropna(subset=["u", "c"])
        rec = {"psc": psc, "days": len(g)}
        if len(g) < MIN_DAYS:
            rec["balance_vs_charge"] = "thin"
            rows.append(rec)
            continue
        for seed in SEEDS:
            rho, p = within_month_perm(g.u.to_numpy(), g.c.to_numpy(), g.month.to_numpy(), seed=seed)
            rec["rho"], rec[f"p_seed{seed}"] = rho, p
        gl = g.dropna(subset=["c_lag"])
        if len(gl) >= MIN_DAYS:
            rec["rho_lag"], rec["p_lag"] = within_month_perm(
                gl.u.to_numpy(), gl.c_lag.to_numpy(), gl.month.to_numpy(), seed=SEEDS[0])
        rec["u_mean"] = float(g.u.mean())
        if np.isnan(rec["rho"]):
            # u is constant (a book never net long on any day): nothing to correlate
            rec["balance_vs_charge"] = "untestable: exposure constant"
            rows.append(rec)
            continue
        sig =rec["rho"] < 0 and all(rec[f"p_seed{s}"] < ALPHA for s in SEEDS)
        rec["balance_vs_charge"] = "tightens when charge is high" if sig else "no association detected"
        rows.append(rec)
    return pd.DataFrame(rows)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def bh_count(p: np.ndarray, q: float) -> int:
    p = np.sort(p[~np.isnan(p)])
    ok = np.flatnonzero(p <= q * np.arange(1, len(p) + 1) / len(p))
    return int(ok[-1] + 1) if len(ok) else 0


def main() -> None:
    t0 = time.time()
    b5 = pd.read_parquet(BP1_05).query("year == 2025 and basis == 'loc'")
    bal = b5[b5.off_share > BALANCED][["psc", "off_share", "gross"]]
    pnl = pd.read_parquet(BP4)[["psc", "pnl_lmp", "pnl_supply_lmp", "pnl_demand_lmp", "clr_mwh", "tail_flag"]]
    b8 = pd.read_parquet(BP08)[["psc", "offset_share", "charge_usd", "charge_unnetted_usd",
                                "avoided_usd", "avoided_leg_removed_usd"]]
    a = bal.merge(pnl, on="psc", how="left").merge(b8, on="psc", how="left")
    a["avoided_pub_rate_usd"] = a.avoided_usd * RATE_PUBLISHED_NET / RATE_FLAT
    a["avoided_to_profit"] = a.avoided_usd / a.pnl_lmp
    a["profit_after_charge"] = a.pnl_lmp - a.charge_usd
    a["profit_if_unnetted"] = a.pnl_lmp - a.charge_unnetted_usd
    st = [statement(p, x, y, z) for p, x, y, z in
          zip(a.pnl_lmp, a.avoided_usd, a.avoided_pub_rate_usd, a.avoided_leg_removed_usd)]
    a["statement"] = [s for s, _ in st]
    a["statement_robustness"] = [r for _, r in st]
    a["exact"] = a.off_share > EXACT

    con = duckdb.connect()
    con.sql("set threads=4; set memory_limit='6GB'")
    dd = days_table(hourly(con), set(bal.psc))
    b = part_b(dd)
    pp = a.merge(b, on="psc", how="left").sort_values("off_share", ascending=False)
    pp.to_parquet(OUT / "bp1_04_participants_2025.parquet", index=False)
    dd.to_parquet(OUT / "bp1_04_days_2025.parquet", index=False)

    tested = pp[pp.balance_vs_charge.isin(["tightens when charge is high", "no association detected"])]
    summ = {
        "participants": int(len(pp)), "exact_above_99": int(pp.exact.sum()),
        "avoided_exceeds_profit": int((pp.statement == "avoided exceeds profit").sum()),
        "avoided_exceeds_profit_robust": int(((pp.statement == "avoided exceeds profit")
                                              & (pp.statement_robustness == "robust")).sum()),
        "exact_avoided_exceeds_profit": int(((pp.statement == "avoided exceeds profit") & pp.exact).sum()),
        "sum_avoided_usd": float(pp.avoided_usd.sum()), "sum_pnl_lmp": float(pp.pnl_lmp.sum()),
        "part_b": pp.balance_vs_charge.value_counts().to_dict(),
        "part_b_bh_q05_seed1879": bh_count(tested[f"p_seed{SEEDS[0]}"].to_numpy(), 0.05),
        "part_b_rho_negative": int((tested.rho < 0).sum()), "part_b_tested": int(len(tested)),
        "inputs": {"bp08": {"path": "~/" + str(BP08.relative_to(Path.home())), "sha256": sha(BP08)}},
        "runtime_s": round(time.time() - t0, 1),
    }
    (OUT / "bp1_04_summary_2025.json").write_text(json.dumps(summ, indent=1, default=str) + "\n")
    print(json.dumps(summ, indent=1, default=str))


if __name__ == "__main__":
    main()
