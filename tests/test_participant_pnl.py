"""BP-04 (caisopeia #1878): sign convention, tail rule and tolerance in
src/analysis/participant_pnl.py, and the DuckDB build on a hand-built hour."""
import pathlib
import sys

import duckdb
import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
import analysis.participant_pnl as pnl  # noqa: E402


def test_supply_earns_da_minus_rt_and_demand_the_reverse():
    s, d = pnl.side_pnl(np.array([10.0]), np.array([4.0]), np.array([3.0]))   # DA - RT = 3
    assert s[0] == 30.0 and d[0] == -12.0


@pytest.mark.parametrize("act,neg,pos,total,want", [
    (12, 9, 3, -1.0, "sustained loss"), (12, 8, 4, -1.0, ""),
    (12, 3, 9, 5.0, "sustained gain"), (12, 9, 3, 1.0, ""),      # sign of total must agree
    (5, 5, 0, -1.0, ""), (6, 6, 0, -1.0, "sustained loss")])
def test_tail_rule(act, neg, pos, total, want):
    assert pnl.tail(act, neg, pos, total) == want


def test_within_tolerance():
    assert pnl.within(88.0, 80.0) and not pnl.within(89.0, 80.0)
    assert pnl.within(-11.0, -10.0) and not pnl.within(-11.5, -10.0)


def test_build_prices_named_nodes_and_gives_unnamed_nodes_mce_only(tmp_path, monkeypatch):
    t = pd.Timestamp("2025-06-01 19:00")          # 12:00 PDT, June
    clr = pd.DataFrame({
        "psc": [1, 1, 2], "pnode": [10, 99, 10], "node": ["A", None, "A"], "ts_gmt": [t] * 3,
        "basis": ["loc", "sys", "loc"], "clr_supply_mw": [5.0, 2.0, 0.0],
        "clr_demand_mw": [0.0, 0.0, 3.0]})
    sp = pd.DataFrame({"ts_gmt": [t, t], "node": ["A", "B"], "spread_lmp": [4.0, 9.0],
                       "spread_mce": [1.0, 1.0], "spread_mcc": [2.5, 8.0],
                       "spread_mcl": [0.5, 0.0]})
    clr.to_parquet(tmp_path / "c.parquet"); (tmp_path / "s").mkdir()
    sp.to_parquet(tmp_path / "s" / "month=06.parquet")
    monkeypatch.setattr(pnl, "CLEARING", tmp_path / "c.parquet")
    monkeypatch.setattr(pnl, "SPREAD", tmp_path / "s")
    out = pnl.build(duckdb.connect()).set_index(["psc", "pnode"])
    assert out.loc[(1, 10), "month"] == "2025-06"
    assert out.loc[(1, 10), "sup_lmp"] == 20.0 and out.loc[(1, 10), "sup_mcc"] == 12.5
    assert out.loc[(2, 10), "dem_lmp"] == -12.0
    # unnamed node: MCE from the hour's system spread, nothing else
    assert out.loc[(1, 99), "sup_mce"] == 2.0
    assert pd.isna(out.loc[(1, 99), "sup_lmp"])
    # components add up to the LMP at a named node
    r = out.loc[(1, 10)]
    assert r.sup_mce + r.sup_mcc + r.sup_mcl == pytest.approx(r.sup_lmp)
