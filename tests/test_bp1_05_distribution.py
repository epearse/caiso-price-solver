"""BP1-05: offsetting shares and their split by location class
(src/analysis/bp1_05_distribution.py)."""
import pathlib
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
import analysis.bp1_05_distribution as bp  # noqa: E402

H1, H2 = pd.Timestamp("2025-03-01 10:00"), pd.Timestamp("2025-03-01 11:00")


def frame(rows):
    return pd.DataFrame(rows, columns=["psc", "ts_gmt", "cls", "s", "d"])


def test_split_is_exact_and_across_is_the_remainder():
    # psc 1, H1: sells 10 at a hub, buys 10 at a node -> all offset is across classes.
    # psc 1, H2: sells 4 and buys 4 at hubs, sells 2 at a node -> 8 within hubs, 0 else.
    h = frame([(1, H1, "hub", 10, 0), (1, H1, "node", 0, 10),
               (1, H2, "hub", 4, 4), (1, H2, "node", 2, 0)])
    p = bp.participant_offsets(h).set_index("psc").loc[1]
    assert p.gross == 30
    assert p.off == 20 + 8
    assert (p.off_hub, p.off_node, p.off_across) == (8, 0, 20)
    assert p.off_share == pytest.approx(28 / 30)
    assert p.share_of_offset_hub + p.share_of_offset_node + p.share_of_offset_across == pytest.approx(1)


def test_one_class_only_and_zero_gross():
    h = frame([(2, H1, "node", 5, 3), (3, H1, "node", 0, 0)])
    p = bp.participant_offsets(h).set_index("psc")
    assert p.loc[2, "off_node"] == 6 and p.loc[2, "off_hub"] == 0 and p.loc[2, "off_across"] == 0
    assert np.isnan(p.loc[3, "off_share"])


def test_offset_is_hourly_not_annual():
    # Supply in one hour and demand in the next do not offset.
    h = frame([(4, H1, "node", 10, 0), (4, H2, "node", 0, 10)])
    assert bp.participant_offsets(h).off_share.iloc[0] == 0


def test_book_kinds():
    bal = pd.DataFrame(dict(share_of_offset_hub=[0.9, 0.1, 0.5], share_of_offset_node=[0.1, 0.85, 0.3],
                            gross=[1.0, 1.0, 2.0]))
    k = bp.book_kinds(bal)
    assert {x: v["participants"] for x, v in k.items()} == {"hub": 1, "node": 1, "mixed": 1}
    assert k["mixed"]["share_of_balanced_gross"] == 0.5


def test_histogram_top_bin_includes_one_and_weights_by_gross():
    p = pd.DataFrame(dict(off_share=[1.0, 0.95, 0.05, np.nan], gross=[10.0, 30.0, 60.0, 0.0]))
    hst = bp.histogram(p)
    assert hst["participants"][9] == 2 and hst["participants"][0] == 1 and sum(hst["participants"]) == 3
    assert hst["share_of_cleared_mwh"][9] == 40.0
