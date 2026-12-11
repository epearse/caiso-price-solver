"""Negative control for caisopeia #1936's set-level test: shift the outcome calendar by whole weeks.

At a shift of k days (a multiple of 7, |k| in 14..119) the call on day d meets the outcome of
day d+k at the same hour, which breaks any true alignment and keeps every series' own
persistence and seasonality. If the week-block placebo is calibrated, the set test rejects
about 5 % of the time at p < 0.05.

Run:  .venv/bin/python src/analysis/bp2_02_shift_control.py data/derived/bp2/followup/shift_control.json
(about 4 min and 7 GB at 500 draws; the result is quoted in docs/bp2_02_followup.md)
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import bp2_02_followup as F  # noqa: E402
from db import connect  # noqa: E402

DRAWS = 500
SHIFTS = [s * 7 * k for k in range(2, 18) for s in (1, -1)]   # +-14 .. +-119 days, 32 shifts


def shifted(d: pd.DataFrame, k: int) -> pd.DataFrame:
    o = d[["pnode", "day_pt", "slot", "out"]].copy()
    o["day_pt"] = o.day_pt - pd.Timedelta(days=k)              # outcome of day d+k lands on d
    x = d.drop(columns=["out", "hit"]).merge(o, on=["pnode", "day_pt", "slot"], how="inner")
    x["hit"] = np.where((x.call != 0) & (x.out != 0), (x.call == x.out).astype(float), np.nan)
    return x


def one(d: pd.DataFrame, focus: list) -> dict:
    sk, pooled = F.observed(d)
    tested = sk.index[sk.days >= F.MIN_DAYS].tolist()
    st = F.placebo(d, tested, DRAWS)
    t, summ, z = F.placebo_table(sk, st, pooled, F.bonferroni_z(len(tested)))
    g = F.group_test(t, z, focus)
    return {"p": g["p_upper"], "mean_z_rel": g["mean_z_rel"], "n_focus": g["locations"],
            "fwer_exceed": summ["count_z_rel_above_fwer"]}


def main():
    con = connect(threads=4, memory="4GB")
    out = {}
    for year in (2025, 2024):
        raw = F.frame_2025(con) if year == 2025 else F.frame_2024(con)
        d = F.prepare(raw, year, F.top_constraint(con, year))
        focus = [p for p in F.BP2_02_21]
        base = one(d, focus)
        rows = []
        for k in SHIFTS:
            r = one(shifted(d, k), focus)
            rows.append({"shift": k, **r})
            print(year, k, round(r["p"], 4), round(r["mean_z_rel"], 3), r["fwer_exceed"], flush=True)
        df = pd.DataFrame(rows)
        out[year] = {"unshifted_500_draws": base, "shifts": len(df),
                     "reject_005": int((df.p < 0.05).sum()),
                     "reject_0018_or_less": int((df.p <= 0.018).sum()),
                     "mean_z_rel_shifted": float(df.mean_z_rel.mean()),
                     "sd_z_rel_shifted": float(df.mean_z_rel.std(ddof=1)),
                     "fwer_exceed_total": int(df.fwer_exceed.sum()),
                     "rows": rows}
    Path(sys.argv[1]).write_text(json.dumps(out, indent=1, default=float))
    print(json.dumps({y: {k: v for k, v in o.items() if k != "rows"} for y, o in out.items()},
                     indent=1, default=float))
    print("DONE")


if __name__ == "__main__":
    main()
