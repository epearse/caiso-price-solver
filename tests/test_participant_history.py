"""BP-05: participant panel and dated breaks (src/analysis/participant_history.py)."""
import pathlib
import sys

import pandas as pd
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
from analysis.participant_history import breaks, month_panel  # noqa: E402
from db import connect  # noqa: E402

MONTHS = [f"2024-{m:02d}" for m in range(1, 9)]


def _panel(psc, months, supply, demand=None, offset=0.0):
    demand = demand or [0.0] * len(months)
    return pd.DataFrame(dict(psc=psc, month=months, sub_supply_mwh=supply, sub_demand_mwh=demand,
                             offset_sub=offset))


def test_entry_exit_and_reentry_are_dated():
    p = _panel(7, ["2024-03", "2024-04", "2024-07"], [10.0, 10.0, 10.0])
    b = breaks(p, MONTHS)
    got = {(r.kind, r.month) for r in b.itertuples()}
    assert ("entry", "2024-03") in got
    assert ("exit", "2024-07") in got
    assert ("reentry", "2024-07") in got
    assert b[b.kind == "reentry"].before.item() == 2.0      # May and June inactive


def test_volume_break_needs_three_active_months_before_it():
    p = _panel(1, MONTHS, [10, 10, 10, 31, 10, 10, 10, 10])
    b = breaks(p, MONTHS)
    v = b[b.kind == "volume"]
    assert v.month.tolist() == ["2024-04"]
    assert v.before.item() == 10 and v.after.item() == 31
    # 29 is under 3x: no break
    assert breaks(_panel(1, MONTHS, [10, 10, 10, 29, 10, 10, 10, 10]), MONTHS).empty


def test_offset_and_side_mix_breaks():
    p = _panel(2, MONTHS, [10.0] * 8, [0.0] * 4 + [10.0] * 4,
               offset=[0.0] * 4 + [1.0] * 4)
    b = breaks(p, MONTHS)
    assert set(b[b.month == "2024-05"].kind) == {"offset", "side_mix"}


def _write(tmp, rows, mce):
    v = tmp / "v.parquet"
    m = tmp / "m.parquet"
    pd.DataFrame(rows, columns=["psc", "pnode", "side", "ts_gmt", "mw", "price"]).to_parquet(v)
    pd.DataFrame(mce, columns=["ts_gmt", "mce"]).to_parquet(m)
    return str(v), str(m)


def test_month_panel_cleared_offset_and_distance(tmp_path):
    h1, h2 = pd.Timestamp("2024-07-10 18:00"), pd.Timestamp("2024-07-10 19:00")
    rows = [
        (5, 100, "supply", h1, 10.0, 30.0),   # clears: 30 <= 40, margin 10
        (5, 101, "demand", h1, 10.0, 35.0),   # does not clear: 35 < 40, margin -5
        (5, 100, "supply", h2, 20.0, 50.0),   # no MCE in h2
    ]
    v, m = _write(tmp_path, rows, [(h1, 40.0)])
    p = month_panel(connect(threads=1, memory="1GB"), v, m).iloc[0]
    assert p.month == "2024-07" and p.hours_active == 2 and p.locations == 2
    assert p.sub_supply_mwh == 30 and p.sub_demand_mwh == 10
    assert p.clr_supply_mwh == 10 and p.clr_demand_mwh == 0
    assert p.no_mce_mwh == 20
    # h1: min(10, 10) = 10; h2: min(20, 0) = 0  ->  2 * 10 / 40
    assert p.offset_sub == pytest.approx(0.5)
    assert p.dist_median == -5 and p.near_share == pytest.approx(0.5)


def test_pacific_month_of_a_utc_hour(tmp_path):
    # 2024-08-01 03:00 UTC is 2024-07-31 20:00 Pacific
    h = pd.Timestamp("2024-08-01 03:00")
    v, m = _write(tmp_path, [(5, 100, "supply", h, 1.0, 0.0)], [(h, 10.0)])
    assert month_panel(connect(threads=1, memory="1GB"), v, m).month.item() == "2024-07"
