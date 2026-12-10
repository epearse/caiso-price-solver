"""BP2-03 / BP2-04 (caisopeia #1880): src/analysis/bp2_events_crr.py."""
import pathlib
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src" / "analysis"))
from analysis.bp2_events_crr import (_changes, crr_node, events, haversine_km,  # noqa: E402
                                     node_coords, on_peak, one_sided, pairs_within)


def test_haversine_one_degree_of_latitude():
    assert haversine_km(35.0, -119.0, 36.0, -119.0) == pytest.approx(111.2, abs=0.2)


def test_node_coords_exact_then_substation_then_none():
    loc = pd.DataFrame({"node_id": ["ABC_7_N001", "ABC_7_N002", "XYZ_1_N001"],
                        "lat": [35.0, 35.2, 36.0], "lon": [-119.0, -119.2, -120.0]})
    c = node_coords(loc, pd.Series(["ABC_7_N001", "ABC_9_ND002", "QQQ_1_N001"]))
    assert c.how.tolist()[:2] == ["exact", "substation"] and c.how.isna().iloc[2]
    assert c.lat.iloc[1] == pytest.approx(35.1)


def _ticket(start, end, first_seen, mw=100.0, kind="FORCED"):
    return {"outage_mrid": "1", "resource_id": "R", "outage_type": kind, "curtailment_mw": mw,
            "first_seen_trade_date": pd.Timestamp(first_seen),
            "outage_start_exact": pd.Timestamp(start, tz="America/Los_Angeles").tz_convert("UTC"),
            "outage_end_exact": pd.Timestamp(end, tz="America/Los_Angeles").tz_convert("UTC")}


def test_events_keep_only_unpublished_at_the_bid_deadline():
    t = "2025-06-10"
    rows = [_ticket("2025-06-10 06:00", "2025-06-12 00:00", t),            # kept, D = 6/11
            _ticket("2025-06-10 11:00", "2025-06-12 00:00", t),            # after 10:00: out
            _ticket("2025-06-10 06:00", "2025-06-10 20:00", t),            # ends before D
            _ticket("2025-06-10 06:00", "2025-06-12 00:00", t, mw=20.0),   # too small
            _ticket("2025-06-10 06:00", "2025-06-12 00:00", t, kind="PLANNED")]
    e = events(pd.DataFrame(rows))
    assert len(e) == 1 and str(e.D.iloc[0]) == "2025-06-11"


def test_changes_d_and_d_plus_1_share_the_clean_baseline():
    days = pd.date_range("2025-06-01", periods=12, freq="D")
    v = np.r_[np.full(8, 1.0), 50.0, 5.0, 9.0, 0.0]     # index 8 = T, 9 = D, 10 = D+1
    d = pd.DataFrame({"x": v}, index=pd.MultiIndex.from_arrays([[7] * 12, days],
                                                              names=["pnode", "day"]))
    out = _changes(d).set_index("day")
    D = days[9]
    assert out.loc[D, "d_x"] == pytest.approx(5.0 - 1.0)       # baseline D-8..D-2 = 1
    assert out.loc[D, "d1_x"] == pytest.approx(9.0 - 1.0)      # T's 50 is not in it


def test_on_peak_hour_ending_and_sunday():
    ts = pd.Series(pd.to_datetime([
        "2025-06-11 13:00",   # 06:00 PDT -> HE 7, Wednesday: on
        "2025-06-11 12:00",   # 05:00 PDT -> HE 6: off
        "2025-06-15 20:00"])) # Sunday: off
    assert on_peak(ts).tolist() == [True, False, False]


def test_one_sided_persistence():
    rows = []
    for m in range(1, 13):
        ts = pd.Timestamp(2025, m, 1, 20) + pd.offsets.Week(weekday=2)  # a Wednesday, HE 13/14 PT
        rows.append((1, ts, m, 100.0, 5.0))                # node 1: net supply every month
        rows.append((2, ts, m, 50.0 if m % 2 else 0.0, 0.0 if m % 2 else 50.0))
    lh = pd.DataFrame(rows, columns=["pnode", "ts_gmt", "month_pt", "s_clr", "d_clr"])
    y = one_sided(lh).set_index("pnode")
    assert y.loc[1, "persistent"] and y.loc[1, "side"] == -1 and y.loc[1, "months_on_side"] == 12
    assert not y.loc[2, "persistent"]


def test_crr_node_hub_mapping():
    assert crr_node("TH_SP15_GEN_OFFPEAK-APND") == ("TH_SP15_GEN-APND", "OFF")
    assert crr_node("DLAP_PGAE-APND") == ("DLAP_PGAE-APND", None)


def test_pairs_within_dedupes_per_location_day():
    locs = pd.DataFrame({"pnode": [1], "lat": [35.0], "lon": [-119.0]})
    ev = pd.DataFrame({"outage_mrid": ["a", "b", "c"], "D": ["2025-06-11"] * 3,
                       "lat": [35.05, 35.0, 37.0], "lon": [-119.0, -119.05, -119.0],
                       "curtailment_mw": [60.0, 80.0, 500.0]})
    p = pairs_within(locs, ev, 25.0)
    assert len(p) == 1 and p.n_tickets.iloc[0] == 2 and p.mw.iloc[0] == 140.0
