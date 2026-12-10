"""BP-09: the offsetting-share and location-pair definitions
(src/analysis/bidder_patterns.py, src/analysis/location_pairs.py)."""
import pathlib
import sys

import duckdb
import pandas as pd
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src" / "analysis"))
from analysis.bidder_patterns import node_hour_positions, participant_summary  # noqa: E402
from analysis.location_pairs import (months, month_partials, offset_volume, pair_flows,  # noqa: E402
                                     rank_pairs)  # noqa: E402

H1 = pd.Timestamp("2025-06-01 18:00")
H2 = pd.Timestamp("2025-06-01 19:00")


def _con(rows):
    """rows: (psc, pnode, ts, s, d) -> table scnh with both bases equal."""
    con = duckdb.connect()
    df = pd.DataFrame(rows, columns=["psc", "pnode", "ts_gmt", "s_itm", "d_itm"])
    df["s_sub"], df["d_sub"], df["node_type"] = df.s_itm, df.d_itm, "P Node"
    con.register("_df", df)
    con.sql("create table scnh as select * from _df")
    return con


def _flows(rows):
    con = _con(rows)
    pair_flows(con)
    return con, con.sql("select * from flows").df()


# ---- offsetting share (bidder_patterns.participant_summary) -----------------------

def test_offsetting_share_is_twice_the_matched_part_over_gross():
    # one hour: sells 10 at A, buys 6 at B -> 6 offsets, share 2*6/16
    con = _con([(1, 10, H1, 10.0, 0.0), (1, 20, H1, 0.0, 6.0)])
    r = participant_summary(con).iloc[0]
    assert r.off_itm == pytest.approx(0.75)
    assert r.same_node_itm == pytest.approx(0.0)


def test_offsetting_is_per_hour_not_netted_across_hours():
    # sells 10 in one hour, buys 10 in the next: nothing offsets
    con = _con([(1, 10, H1, 10.0, 0.0), (1, 20, H2, 0.0, 10.0)])
    assert participant_summary(con).iloc[0].off_itm == pytest.approx(0.0)


def test_offsetting_is_per_participant():
    # two participants on opposite sides of the same hour do not offset each other
    con = _con([(1, 10, H1, 10.0, 0.0), (2, 20, H1, 0.0, 10.0)])
    assert participant_summary(con).off_itm.tolist() == [0.0, 0.0]


def test_same_node_share_counts_only_the_node_itself():
    con = _con([(1, 10, H1, 5.0, 3.0), (1, 20, H1, 0.0, 2.0)])
    r = participant_summary(con).iloc[0]
    assert r.same_node_itm == pytest.approx(2 * 3 / 10)
    assert r.off_itm == pytest.approx(2 * 5 / 10)


def test_cleared_uses_the_system_energy_price_at_or_beyond(tmp_path):
    v = pd.DataFrame([
        dict(pnode=10, psc=1, node_type="P Node", side="supply", ts_gmt=H1, step=1, mw=4.0, price=30.0),
        dict(pnode=10, psc=1, node_type="P Node", side="supply", ts_gmt=H1, step=2, mw=5.0, price=31.0),
        dict(pnode=20, psc=1, node_type="P Node", side="demand", ts_gmt=H1, step=1, mw=7.0, price=30.0),
        dict(pnode=20, psc=1, node_type="P Node", side="demand", ts_gmt=H1, step=2, mw=8.0, price=29.0),
    ])
    v.to_parquet(tmp_path / "v.parquet")
    pd.DataFrame(dict(ts_gmt=[H1], mce=[30.0])).to_parquet(tmp_path / "m.parquet")
    con = duckdb.connect()
    node_hour_positions(con, tmp_path / "v.parquet", tmp_path / "m.parquet")
    r = con.sql("select pnode, s_itm, d_itm, s_sub, d_sub from scnh order by pnode").df()
    assert r.s_itm.tolist() == [4.0, 0.0] and r.d_itm.tolist() == [0.0, 7.0]
    assert r.s_sub.tolist() == [9.0, 0.0] and r.d_sub.tolist() == [0.0, 15.0]


# ---- pairing (location_pairs.pair_flows) -----------------------------------------

def test_one_supply_one_demand_pairs_the_smaller_leg():
    _, f = _flows([(1, 10, H1, 10.0, 0.0), (1, 20, H1, 0.0, 6.0)])
    assert len(f) == 1
    r = f.iloc[0]
    assert (r.sell_node, r.buy_node) == (10, 20)
    assert r.v == pytest.approx(6.0) and r.vmin == pytest.approx(6.0)


def test_two_by_two_allocates_in_proportion():
    # S = {A: 30, B: 10}, D = {C: 20, E: 20}; M = 40 -> v = S_a * D_b * 40 / (40 * 40)
    _, f = _flows([(1, 1, H1, 30.0, 0.0), (1, 2, H1, 10.0, 0.0),
                   (1, 3, H1, 0.0, 20.0), (1, 4, H1, 0.0, 20.0)])
    v = {(r.sell_node, r.buy_node): r.v for r in f.itertuples()}
    assert v == pytest.approx({(1, 3): 15.0, (1, 4): 15.0, (2, 3): 5.0, (2, 4): 5.0})


def test_only_the_matched_part_is_allocated_and_no_leg_is_overdrawn():
    rows = [(1, 1, H1, 30.0, 0.0), (1, 2, H1, 10.0, 0.0), (1, 3, H1, 0.0, 5.0),
            (1, 4, H1, 0.0, 3.0)]
    _, f = _flows(rows)
    assert f.v.sum() == pytest.approx(8.0)                   # min(40, 8)
    by_sell = f.groupby("sell_node").v.sum()
    by_buy = f.groupby("buy_node").v.sum()
    assert by_sell[1] <= 30.0 and by_sell[2] <= 10.0
    assert by_buy[3] == pytest.approx(5.0) and by_buy[4] == pytest.approx(3.0)
    # the bound ignores allocation: each pair's own min
    assert f.vmin.sum() == pytest.approx(5 + 3 + 5 + 3)


def test_same_node_offset_is_a_self_pair_and_only_the_net_leg_crosses():
    _, f = _flows([(1, 10, H1, 5.0, 3.0), (1, 20, H1, 0.0, 2.0)])
    v = {(r.sell_node, r.buy_node): r.v for r in f.itertuples()}
    assert v == pytest.approx({(10, 10): 3.0, (10, 20): 2.0})


def test_no_pair_across_participants_or_hours():
    _, f = _flows([(1, 10, H1, 10.0, 0.0), (2, 20, H1, 0.0, 10.0),
                   (3, 10, H1, 10.0, 0.0), (3, 20, H2, 0.0, 10.0)])
    assert f.empty


def test_direction_is_kept():
    _, f = _flows([(1, 10, H1, 4.0, 0.0), (1, 20, H1, 0.0, 4.0),
                   (2, 20, H1, 1.0, 0.0), (2, 10, H1, 0.0, 1.0)])
    v = {(r.sell_node, r.buy_node): r.v for r in f.itertuples()}
    assert v == pytest.approx({(10, 20): 4.0, (20, 10): 1.0})


def test_pairs_reconcile_to_the_offsetting_numerator():
    # a messy book: several participants, hours, same-node and cross legs
    rows = [(1, 1, H1, 12.0, 4.0), (1, 2, H1, 3.0, 0.0), (1, 3, H1, 0.0, 9.0),
            (1, 4, H1, 0.0, 1.5), (1, 1, H2, 0.0, 7.0), (1, 5, H2, 2.0, 0.0),
            (2, 3, H1, 6.0, 6.0), (2, 4, H1, 0.0, 20.0), (2, 9, H1, 0.5, 0.0),
            (3, 7, H2, 8.0, 0.0)]
    con, f = _flows(rows)
    off = offset_volume(con)
    assert f.v.sum() == pytest.approx(off.offset_mwh.sum())
    per = f.groupby("psc").v.sum()
    for r in off.itertuples():
        assert per.get(r.psc, 0.0) == pytest.approx(r.offset_mwh)
    # and the summary's share is 2 x that over gross
    s = participant_summary(con).set_index("psc")
    for r in off.itertuples():
        if r.offset_mwh:
            assert s.loc[r.psc, "off_itm"] == pytest.approx(2 * r.offset_mwh / r.gross_mwh)


def test_row_order_does_not_change_the_result():
    rows = [(1, 1, H1, 30.0, 0.0), (1, 2, H1, 10.0, 0.0), (1, 3, H1, 0.0, 25.0),
            (1, 4, H1, 0.0, 5.0), (1, 2, H2, 0.0, 1.0), (1, 4, H2, 1.0, 0.0)]
    key = ["psc", "ts_gmt", "sell_node", "buy_node"]
    a = _flows(rows)[1].sort_values(key).reset_index(drop=True)
    b = _flows(rows[::-1])[1].sort_values(key).reset_index(drop=True)
    pd.testing.assert_frame_equal(a, b)


# ---- ranking (location_pairs.rank_pairs) -----------------------------------------

def test_ranking_counts_holders_hours_and_concentration():
    holders = pd.DataFrame([
        # pair (10, 20): two holders, 30 and 10 MWh, both in the same 2 hours
        dict(sell_node=10, buy_node=20, psc=1, month="2025-06", mwh=30.0, mwh_min=30.0, hours=2),
        dict(sell_node=10, buy_node=20, psc=2, month="2025-06", mwh=10.0, mwh_min=10.0, hours=2),
        # its reverse, small
        dict(sell_node=20, buy_node=10, psc=3, month="2025-06", mwh=1.0, mwh_min=1.0, hours=1),
        # a self pair
        dict(sell_node=30, buy_node=30, psc=1, month="2025-06", mwh=5.0, mwh_min=5.0, hours=5),
    ])
    pair_hours = pd.DataFrame([dict(sell_node=10, buy_node=20, month="2025-06", hours=2),
                               dict(sell_node=20, buy_node=10, month="2025-06", hours=1),
                               dict(sell_node=30, buy_node=30, month="2025-06", hours=5)])
    con = duckdb.connect()
    con.register("_h", holders)
    con.register("_p", pair_hours)
    con.sql("create table holders_acc as select * from _h")
    con.sql("create table pairhours_acc as select * from _p")
    p = rank_pairs(con).set_index(["sell_node", "buy_node"])
    top = p.loc[(10, 20)]
    assert top.rank_mwh == 1 and top.holders == 2 and top.hours == 2
    assert top.hhi == pytest.approx(0.75 ** 2 + 0.25 ** 2)
    assert top.top_share == pytest.approx(0.75) and top.top_holder == 1
    assert top.reverse_mwh == pytest.approx(1.0)
    assert top.mw_when_held == pytest.approx(20.0)
    assert p.loc[(30, 30)].self_pair and pd.isna(p.loc[(30, 30)].reverse_mwh)
    assert p.share_of_offset.sum() == pytest.approx(1.0)


def test_holders_spanning_months_sum_and_hours_add():
    # the same holder in two months: one holder, volumes and hours add across months
    con, _ = _flows([(1, 10, H1, 4.0, 0.0), (1, 20, H1, 0.0, 4.0)])
    month_partials(con, "cleared", "2025-06")
    df = pd.DataFrame([(1, 10, H2, 2.0, 0.0), (1, 20, H2, 0.0, 2.0)],
                      columns=["psc", "pnode", "ts_gmt", "s_itm", "d_itm"])
    con.register("_m2", df)
    con.sql("create or replace table scnh as select * from _m2")
    pair_flows(con)
    month_partials(con, "cleared", "2025-07")
    p = rank_pairs(con).iloc[0]
    assert (p.holders, p.hours, p.holder_hours) == (1, 2, 2)
    assert p.mwh == pytest.approx(6.0)


def test_months_cover_the_pacific_year_without_overlap():
    m = months()
    assert len(m) == 12
    assert m[0][1] == "2025-01-01 08:00:00" and m[-1][2] == "2026-01-01 08:00:00"
    assert m[2][2] == "2025-04-01 07:00:00"        # PDT edge
    assert all(a[2] == b[1] for a, b in zip(m, m[1:]))


def test_month_partials_feed_rank_pairs():
    # participant 1 holds (10, 20) in two hours, participant 2 in one of them
    con, _ = _flows([(1, 10, H1, 4.0, 0.0), (1, 20, H1, 0.0, 4.0),
                     (1, 10, H2, 2.0, 0.0), (1, 20, H2, 0.0, 2.0),
                     (2, 10, H1, 1.0, 0.0), (2, 20, H1, 0.0, 3.0)])
    assert month_partials(con, "cleared", "2025-06") == 2
    p = rank_pairs(con).iloc[0]
    assert (p.sell_node, p.buy_node, p.holders, p.hours) == (10, 20, 2, 2)
    assert p.holder_hours == 3 and p.mwh == pytest.approx(7.0)
    off = con.sql("select sum(offset_mwh) from offsets_acc").fetchall()[0][0]
    assert off == pytest.approx(7.0)
