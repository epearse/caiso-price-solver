"""BP-03: cleared positions at the location price, and the reconciliation
(src/analysis/nodal_clearing.py)."""
import pathlib
import sys

import pandas as pd
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
import analysis.bp3_v186155 as bp3  # noqa: E402
import analysis.nodal_clearing as nc  # noqa: E402
from db import connect  # noqa: E402

H = pd.Timestamp("2025-07-10 18:00")


@pytest.fixture
def world(tmp_path, monkeypatch):
    # pnode 1 is named N1 (DA LMP 60, MCE 40); pnode 2 is unnamed.
    blocks = pd.DataFrame([
        (7, 1, H, "supply", 10.0, 50.0),   # clears at 60, not at MCE 40
        (7, 1, H, "demand", 4.0, 55.0),    # clears at MCE 40 (55 >= 40), not at 60
        (8, 1, H, "supply", 5.0, 30.0),    # clears at both
        (8, 2, H, "demand", 6.0, 45.0),    # unnamed: judged at MCE, clears
    ], columns=["psc", "pnode", "ts_gmt", "side", "mw", "price"])
    blocks.to_parquet(tmp_path / "v.parquet")
    (tmp_path / "spread").mkdir()
    pd.DataFrame(dict(ts_gmt=[H], node=["N1"], da_lmp=[60.0], rt_lmp=[55.0],
                      spread_lmp=[5.0])).to_parquet(tmp_path / "spread" / "m.parquet")
    pd.DataFrame(dict(ts_gmt=[H], mce=[40.0])).to_parquet(tmp_path / "mce.parquet")
    pd.DataFrame(dict(pseudo_node_id=[1, 2], node_id=["N1", None], grade=["accepted", "ambiguous"],
                      link_basis=["support_signature", None])).to_parquet(tmp_path / "xw.parquet")
    pd.DataFrame(dict(INTERVALSTARTTIME_GMT=["2025-07-10T18:00:00-00:00"], NODE_ID=["N1"],
                      MW=[15.0])).to_parquet(tmp_path / "clr.parquet")
    monkeypatch.setattr(bp3, "VIRTUALS", tmp_path / "v.parquet")
    monkeypatch.setattr(bp3, "SPREAD", tmp_path / "spread" / "*.parquet")
    monkeypatch.setattr(bp3, "MCE", tmp_path / "mce.parquet")
    monkeypatch.setitem(bp3.XW, 2025, tmp_path / "xw.parquet")
    monkeypatch.setattr(nc, "CB_CLR", tmp_path / "clr.parquet")
    monkeypatch.setattr(nc, "OUT", tmp_path / "out.parquet")
    con = connect(threads=1, memory="1GB")
    nc.require_current_crosswalk(con)
    bp3.blocks_view(con)
    nc.build(con)
    return con, pd.read_parquet(tmp_path / "out.parquet").set_index(["psc", "pnode"])


def test_location_price_and_system_price_are_both_carried(world):
    _, df = world
    r = df.loc[(7, 1)]
    assert r.basis == "loc" and r.node == "N1" and r.link_basis == "support_signature"
    assert (r.clr_supply_mw, r.clr_demand_mw, r.net_mw) == (10.0, 0.0, 10.0)
    assert (r.clr_supply_sys_mw, r.clr_demand_sys_mw, r.net_sys_mw) == (0.0, 4.0, -4.0)


def test_unnamed_location_is_kept_and_flagged(world):
    _, df = world
    r = df.loc[(8, 2)]
    assert r.basis == "sys" and pd.isna(r.node) and pd.isna(r.link_basis)
    assert r.net_mw == r.net_sys_mw == -6.0


def test_reconciliation_against_published_net(world):
    con, _ = world
    rep = nc.reconcile(con)
    s = rep["named_node_hours"]
    # N1: location estimate 10 + 5 = 15 = published; system estimate -4 + 5 = 1.
    assert s["n"] == 1 and s["within_tol_loc"] == 1.0 and s["within_tol_sys"] == 0.0
    assert s["mae_sys_mw"] == pytest.approx(14.0)
    assert rep["by_link_basis"]["support_signature"]["n"] == 1


def test_an_old_crosswalk_is_refused(tmp_path, monkeypatch):
    pd.DataFrame(dict(pseudo_node_id=[1], node_id=["N1"])).to_parquet(tmp_path / "old.parquet")
    monkeypatch.setitem(bp3.XW, 2025, tmp_path / "old.parquet")
    with pytest.raises(SystemExit, match="1877"):
        nc.require_current_crosswalk(connect(threads=1, memory="1GB"))
