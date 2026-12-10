"""BP2 (caisopeia #1880): the measures in src/analysis/bp2_v172906.py."""
import pathlib
import sys

import duckdb
import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src" / "analysis"))
from analysis.bp2_v172906 import (auc, bonferroni_z, location_hours,  # noqa: E402
                                  participant_hours, skill_by_location, standardised)

D = pd.Timestamp("2025-06-03 18:00")       # day D; D-1 and D-2 at the same hour
D1, D2 = D - pd.Timedelta(hours=24), D - pd.Timedelta(hours=48)


def _con():
    con = duckdb.connect()
    con.execute("set TimeZone='UTC'")
    return con


def _virt(con, rows):
    df = pd.DataFrame(rows, columns=["psc", "pnode", "side", "ts_gmt", "mw", "price"])
    df["node_type"], df["step"] = "P Node", 1
    con.register("_v", df)
    con.sql("create or replace table virt as select * from _v")


# ---- BP2-06 -------------------------------------------------------------------------

def test_participant_hours_bands_itm_and_pivotal():
    con = _con()
    _virt(con, [(1, 10, "supply", D, 5.0, 30.00),    # at the price, in the money
                (1, 11, "demand", D, 3.0, 30.40),    # within $0.50, in the money
                (1, 12, "supply", D, 7.0, 32.00),    # within $2 only, out of the money
                (2, 10, "demand", D, 4.0, 10.00)])   # far, out of the money
    con.sql(f"create table base as select '{D}'::timestamp ts_gmt, 30.0 p")
    con.sql(f"create table piv as select 1::bigint psc, '{D}'::timestamp ts_gmt, -0.5 impact")
    ph = participant_hours(con, "virt", "base", "piv").set_index("psc")
    a, b = ph.loc[1], ph.loc[2]
    assert a.mw_at == 5 and a.mw_010 == 5 and a.mw_050 == 8 and a.mw_100 == 8 and a.mw_200 == 15
    assert a.s_itm == 5 and a.d_itm == 3 and a.sub_gross == 15
    assert a.pivotal and a.impact == -0.5
    assert not b.pivotal and b.impact == 0 and b.mw_200 == 0 and b.d_itm == 0


def test_auc_ranks_and_ties():
    assert auc(np.array([1, 2, 3, 4]), np.array([0, 0, 1, 1])) == 1.0
    assert auc(np.array([1, 1, 1, 1]), np.array([0, 1, 0, 1])) == 0.5


def test_standardised_observed_equals_expected_when_rate_is_shared():
    ph = pd.DataFrame({"psc": [1, 1, 2, 2], "x": [0.0, 50.0, 0.0, 50.0],
                       "pivotal": [False, True, False, True]})
    t = standardised(ph, "x")
    assert np.allclose(t.oe, 1.0) and (t.observed == 1).all()


def test_bonferroni_z():
    assert bonferroni_z(1) == pytest.approx(1.959964, abs=1e-4)
    assert bonferroni_z(1317) == pytest.approx(4.1195, abs=1e-3)


# ---- BP2-01 / BP2-02 ---------------------------------------------------------------

def _priced(con, da, rt, rt_d1, rt_d2):
    sp = pd.DataFrame({"ts_gmt": [D, D1, D2], "node": "N_A",
                       "da_lmp": [da, 0.0, 0.0], "rt_lmp": [rt, rt_d1, rt_d2]})
    con.register("_s", sp)
    con.sql("create or replace table sp as select * from _s")
    con.sql("create or replace table xw as "
            "select 10::bigint pseudo_node_id, 'N_A' node_id, 'support_signature' link_basis "
            "union all select 11, null, null")


def test_location_clearing_pnl_and_both_benchmarks():
    con = _con()
    # one price, both sides at $40; DA comes in at $45 -> the supply side clears
    _virt(con, [(1, 10, "supply", D, 2.0, 40.0), (1, 10, "demand", D, 2.0, 40.0),
                (1, 11, "supply", D, 9.0, 40.0)])          # unlinked node: dropped
    _priced(con, da=45.0, rt=42.0, rt_d1=50.0, rt_d2=30.0)
    location_hours(con, "virt", "xw", "sp", (1,))
    r = con.sql("select * from lh").df()
    assert len(r) == 1
    r = r.iloc[0]
    assert r.centre == 40 and r.gap == 0
    assert r.s_clr == 2 and r.d_clr == 0 and r.pnl == pytest.approx(2 * (45 - 42))
    # D-1 benchmark: centre moved to 50 -> DA 45 below it -> demand clears, loses
    assert r.s_clr_b == 0 and r.d_clr_b == 2 and r.pnl_b == pytest.approx(-2 * 3)
    # D-2 benchmark: centre moved to 30 -> supply clears, same as actual
    assert r.s_clr_b2 == 2 and r.pnl_b2 == pytest.approx(r.pnl)


def test_one_sided_location_has_no_centre_and_clears_on_location_price():
    con = _con()
    _virt(con, [(1, 10, "demand", D, 3.0, 50.0)])
    _priced(con, da=45.0, rt=60.0, rt_d1=0.0, rt_d2=0.0)
    location_hours(con, "virt", "xw", "sp", (1,))
    r = con.sql("select * from lh").df().iloc[0]
    assert pd.isna(r.centre)
    assert r.d_clr == 3 and r.pnl == pytest.approx(-3 * (45 - 60))


def test_skill_hit_and_ties():
    lh = pd.DataFrame({
        "psc": 1, "pnode": 10,
        "day_pt": pd.to_datetime(["2025-06-01", "2025-06-01", "2025-06-02", "2025-06-02"]),
        "centre": [50.0, 40.0, 45.0, 60.0],
        "da": [45.0, 45.0, 45.0, 45.0],
        "rt": [55.0, 50.0, 70.0, 45.0]})
    s = skill_by_location(lh, min_days=1).loc[(1, 10)]
    # hits: buy & rose (1); sell & rose (0); centre==da (tie, out); rt==da (tie, out)
    assert s.hours == 4 and s.hit == 0.5
    assert s.mae_centre == pytest.approx((5 + 10 + 25 + 15) / 4)
    assert s.mae_da == pytest.approx((10 + 5 + 25 + 0) / 4)
