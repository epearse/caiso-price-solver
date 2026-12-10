"""BP-01: day-ahead minus real-time spread table (src/analysis/da_rt_spread.py)."""
import pathlib
import sys

import pandas as pd
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
from analysis.da_rt_spread import build, coverage  # noqa: E402
from db import connect  # noqa: E402

KINDS = {"LMP": 1.0, "MCE": 0.7, "MCC": 0.2, "MCL": 0.1}   # LMP = MCE + MCC + MCL


def _write(tmp, hours, nodes, rt_skip=(), award_nodes=None):
    """hours: UTC hour starts. DA price = 50 x share, RT = 40 x share, so every
    component's spread is 10 x its share. rt_skip: (hour, node) with no RT row."""
    da, rt, aw = [], [], []
    for h in hours:
        iso = h.strftime("%Y-%m-%dT%H:%M:%S-00:00")
        for n in nodes:
            for k, w in KINDS.items():
                da.append(dict(INTERVALSTARTTIME_GMT=iso, NODE_ID=n, MARKET_RUN_ID="DAM",
                               LMP_TYPE=k, MW=50.0 * w))
                if (h, n) not in rt_skip:
                    rt.append(dict(ts_gmt=h, node=n, kind=k, fmm=40.0 * w, intervals=4))
        for n in award_nodes or nodes:
            aw.append(dict(INTERVALSTARTTIME_GMT=iso, NODE_ID=n, MW=-25.0))
    paths = {}
    for name, rows in (("dam", da), ("fmm", rt), ("clr", aw)):
        p = tmp / f"{name}.parquet"
        pd.DataFrame(rows).to_parquet(p)
        paths[name] = str(p)
    return paths


def _run(tmp, **kw):
    paths = _write(tmp, **kw)
    con = connect(threads=1, memory="1GB")
    build(con, paths["dam"], paths["fmm"], paths["clr"])
    return con, paths


def test_spread_is_day_ahead_minus_real_time_by_component(tmp_path):
    hours = list(pd.date_range("2025-07-10 00:00", periods=3, freq="h"))
    con, _ = _run(tmp_path, hours=hours, nodes=["DLAP_PGAE-APND", "N1"])
    df = con.execute("select * from spread").df()
    assert len(df) == 6
    for k, w in KINDS.items():
        assert df[f"spread_{k.lower()}"].tolist() == pytest.approx([10.0 * w] * 6)


def test_missing_real_time_leg_stays_null_and_is_counted(tmp_path):
    hours = list(pd.date_range("2025-07-10 00:00", periods=2, freq="h"))
    con, paths = _run(tmp_path, hours=hours, nodes=["N1", "N2"], rt_skip={(hours[1], "N2")})
    df = con.execute("select * from spread order by node, ts_gmt").df()
    assert len(df) == 4                       # the row is kept, not dropped
    assert df.spread_lmp.isna().sum() == 1
    cov = coverage(con, paths["clr"])
    assert cov["rows_da_only"] == 1
    assert cov["cleared_mw_priced_share"] == pytest.approx(0.75)
    assert cov["locations_with_gaps"] == [dict(node="N2", da_missing=0, rt_missing=1, rt_partial=0)]


def test_fall_back_day_has_25_hours_on_the_utc_key(tmp_path):
    # 2025-11-02 Pacific runs 07:00 UTC Nov 2 to 08:00 UTC Nov 3: 25 hours.
    hours = list(pd.date_range("2025-11-02 07:00", "2025-11-03 07:00", freq="h"))
    con, paths = _run(tmp_path, hours=hours, nodes=["N1"])
    cov = coverage(con, paths["clr"])
    assert cov["pacific_days_not_24h"] == {"2025-11-02": 25}
    assert cov["rows"] == 25 and cov["rows_both_legs"] == 25


def test_only_award_locations_are_kept(tmp_path):
    hours = list(pd.date_range("2025-07-10 00:00", periods=1, freq="h"))
    con, _ = _run(tmp_path, hours=hours, nodes=["N1", "N2"], award_nodes=["N1"])
    assert con.execute("select distinct node from spread").fetchall() == [("N1",)]
