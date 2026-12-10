"""BP1-01 (caisopeia #1879): the stability and price-response rules in
src/analysis/bp1_offsetting.py, on hand-built books."""
import pathlib
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
from analysis.bp1_offsetting import (bh_count, book_shape, classify_structure,  # noqa: E402
                                     consecutive, overlap, pacific_month,
                                     permutation_test, price_response, reallocation)


def test_consecutive_skips_gaps_and_ignores_order():
    assert consecutive(["2025-03", "2025-01", "2025-02", "2025-05"]) == [
        ("2025-01", "2025-02"), ("2025-02", "2025-03")]
    assert consecutive(["2025-01", "2025-03"]) == []


def test_overlap_identical_disjoint_and_partial():
    assert overlap(np.array([0.5, 0.5, 0]), np.array([0.5, 0.5, 0])) == pytest.approx(1)
    assert overlap(np.array([1.0, 0]), np.array([0, 1.0])) == 0
    assert overlap(np.array([0.7, 0.3]), np.array([0.4, 0.6])) == pytest.approx(0.7)


@pytest.mark.parametrize("months,trans,ov,want", [
    (2, 1, 0.9, "thin"), (5, 0, np.nan, "thin"),
    (12, 11, 0.5, "fixed"), (12, 11, 0.4999, "shifting")])
def test_classify_structure(months, trans, ov, want):
    assert classify_structure(months, trans, ov) == want


@pytest.mark.parametrize("n,want", [(1, "concentrated"), (5, "concentrated"),
                                    (6, "middle"), (99, "middle"), (100, "ladder")])
def test_book_shape(n, want):
    assert book_shape(n) == want


def test_reallocation_sign_follows_prior_spread():
    p = np.array([10.0, -10.0])                 # pair 0 paid, pair 1 lost
    toward = reallocation(np.array([50.0, 50.0]), np.array([80.0, 20.0]), p)
    away = reallocation(np.array([50.0, 50.0]), np.array([20.0, 80.0]), p)
    assert toward == pytest.approx(6.0) and away == pytest.approx(-6.0)
    # renormalised: scaling a month's volume changes nothing
    assert reallocation(np.array([5.0, 5.0]), np.array([800.0, 200.0]), p) == pytest.approx(6.0)


def test_permutation_detects_chasing_and_not_a_still_book():
    rng = np.random.default_rng(0)
    chase, still = [], []
    for _ in range(11):
        p = rng.normal(0, 5, 40)
        d = (p - p.mean()) / 400                 # shift toward last month's winners
        chase.append((d - d.mean(), p))
        still.append((np.zeros(40), p))
    r, pv = permutation_test(chase)
    assert r > 0 and pv == pytest.approx(1 / 201)
    assert price_response(r, pv) == "moves with prices"
    r0, pv0 = permutation_test(still)
    assert r0 == 0 and pv0 == 1.0
    assert price_response(r0, pv0) == "no price response detected"


def test_price_response_needs_both_sign_and_significance():
    assert price_response(-1.0, 0.001) == "no price response detected"
    assert price_response(1.0, 0.05) == "no price response detected"


def test_pacific_month_assigns_utc_hours_to_local_month():
    ts = pd.Series(pd.to_datetime(["2025-01-01 07:00", "2025-01-01 08:00",
                                   "2025-07-01 06:00", "2025-07-01 07:00"]))
    assert pacific_month(ts).tolist() == ["2024-12", "2025-01", "2025-06", "2025-07"]


def test_bh_count():
    assert bh_count(np.array([0.001, 0.01, 0.04, 0.5, np.nan]), 0.05) == 2
    assert bh_count(np.array([0.5, 0.9]), 0.05) == 0
