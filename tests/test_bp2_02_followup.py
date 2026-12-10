"""BP2-02 follow-up (caisopeia #1936): the placebo and regime machinery."""
import pathlib
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src" / "analysis"))
from analysis.bp2_02_followup import placebo, prepare, regime_z  # noqa: E402


def _frame(n_days=70, seed=0, nodes=(1, 2)):
    """Synthetic location-hours, prices in a range where calls and outcomes vary."""
    rng = np.random.default_rng(seed)
    ts = pd.date_range("2025-01-01 08:00", periods=24 * n_days, freq="h")
    rows = []
    for pn in nodes:
        da = 40 + rng.normal(0, 5, len(ts))
        rows.append(pd.DataFrame({
            "pnode": pn, "node_id": f"N{pn}", "ts_gmt": ts,
            "centre": da + rng.normal(0, 3, len(ts)), "da": da,
            "rt": da + rng.normal(0, 4, len(ts)), "rt_lag48": da + rng.normal(0, 4, len(ts)),
            "da_mcc": rng.normal(0, 3, len(ts))}))
    top = pd.DataFrame({"ts_gmt": ts[::3], "top_cnstr": "C1"})
    return prepare(pd.concat(rows, ignore_index=True), 2025, top)


def test_identity_draw_reproduces_the_day_mean():
    d = _frame()
    stats = placebo(d, [1, 2], draws=5)
    for pn in (1, 2):
        direct = d[d.pnode == pn].groupby("day_pt").hit.mean().dropna().mean()
        assert abs(stats[pn][0][0] - direct) < 1e-12
        assert stats[pn][2][0] == d[d.pnode == pn].dropna(subset=["hit"]).day_pt.nunique()


def test_placebo_destroys_planted_alignment():
    d = _frame(n_days=140)
    # plant a perfect call at node 1: the call always matches real time's side
    m = d.pnode == 1
    d.loc[m, "call"] = d.loc[m, "out"]
    d.loc[m, "hit"] = np.where(d.loc[m, "out"] != 0, 1.0, np.nan)
    st = placebo(d, [1], draws=200)[1][0]
    assert st[0] == 1.0
    assert np.nanmean(st[1:]) < 0.6


def test_slots_are_elapsed_hours_across_dst():
    d = _frame(n_days=320)
    assert d.slot.between(0, 24).all()
    fall = d[d.day_pt == pd.Timestamp("2025-11-02")]
    assert fall.groupby("pnode").slot.nunique().eq(25).all()
    spring = d[d.day_pt == pd.Timestamp("2025-03-09")]
    assert spring.groupby("pnode").slot.nunique().eq(23).all()


def test_regime_excess_zero_when_calls_follow_the_regime_only():
    """A call that equals the stratum's majority outcome and nothing finer has no
    within-stratum excess beyond the independence rate's own bias, which is ~0."""
    d = _frame(n_days=200, nodes=(1,))
    d["call"] = np.where(d.mcc_band >= 2, 1, -1)
    d["out"] = np.where(np.random.default_rng(1).random(len(d)) < np.where(d.mcc_band >= 2, .7, .3), 1, -1)
    d["hit"] = (d.call == d.out).astype(float)
    r0 = regime_z(d, [])
    r1 = regime_z(d, ["mcc_band"])
    assert r0.loc[1, "excess"] > 0.05          # credited without the regime
    # call constant within a stratum: the hour-weighted excess is exactly 0; the statistic
    # is a mean of day means, so a small re-weighting residual remains
    assert abs(r1.loc[1, "excess"]) < 0.01
