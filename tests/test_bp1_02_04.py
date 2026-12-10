"""BP1-02 and BP1-04 (caisopeia #1879): the pair allocation, leg signs, flags, and the
charge-avoidance rules, on hand-built inputs."""
import pathlib
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
from analysis.bp1_02_pair_pnl import allocate, flags, leg_pnl, leg_split, major_mask  # noqa: E402
from analysis.bp1_04_charges import (leave_one_out, spearman, statement,  # noqa: E402
                                     within_month_perm)


# ---------------------------------------------------------------- BP1-02

def test_allocate_shares_the_matched_volume_in_proportion():
    v = allocate(np.array([30.0, 10.0]), np.array([20.0]))
    # matched = min(40, 20) = 20, split 3:1 across the sell legs
    assert v.tolist() == [[15.0], [5.0]]
    assert v.sum() == pytest.approx(20.0)


def test_allocate_with_no_buy_side_is_zero():
    assert allocate(np.array([5.0]), np.array([0.0])).sum() == 0


def test_leg_signs_follow_the_tariff_and_energy_cancels_in_a_pair():
    # supply earns DA - RT at the sell location; demand earns RT - DA at the buy location
    sup, dem = leg_pnl(10.0, spread_sell=4.0, spread_buy=4.0)
    assert (sup, dem) == (40.0, -40.0)
    assert sup + dem == 0      # same spread at both ends (pure energy): the pair is flat
    sup, dem = leg_pnl(10.0, spread_sell=-2.0, spread_buy=-5.0)
    assert sup + dem == pytest.approx(30.0)


def test_major_mask_takes_the_core_and_any_pair_above_one_percent():
    mwh = pd.Series([60.0, 25.0, 10.0, 4.5, 0.5])
    # cumulative share before each pair: 0, .6, .85, .95, .995 -> only the first reaches 50 %;
    # 25 %, 10 % and 4.5 % are each >= 1 %; 0.5 % is not
    assert major_mask(mwh).tolist() == [True, True, True, True, False]


def test_flags_need_more_than_half_the_months():
    f = flags(pd.Series([-1.0, -2.0, 3.0, 4.0]))
    assert (f["months_neg"], f["loses_most_months"], f["gains_most_months"]) == (2, False, False)
    assert flags(pd.Series([-1.0, -2.0, 3.0]))["loses_most_months"]


def test_leg_split_names_a_subsidised_leg():
    assert leg_split(100.0, -40.0) == "subsidised"
    assert leg_split(-100.0, 40.0) == "losing pair, one leg gains"
    assert leg_split(-1.0, -1.0) == "both legs lose"
    assert leg_split(1.0, 1.0) == "both legs gain"


# ---------------------------------------------------------------- BP1-04

def test_statement_is_robust_only_when_every_reading_agrees():
    assert statement(100.0, 150.0, 180.0, 160.0) == ("avoided exceeds profit", "robust")
    assert statement(120.0, 110.0, 135.0, 112.0) == ("profit exceeds avoided", "rate-sensitive")
    # a loss-making book: any positive avoided charge exceeds it
    assert statement(-5.0, 1.0, 1.2, 1.0)[0] == "avoided exceeds profit"


def test_leave_one_out_removes_own_net_from_both_terms():
    n, p = leave_one_out(np.array([100.0]), np.array([150.0]), np.array([80.0]), np.array([20.0]))
    assert (n[0], p[0]) == (40.0, 90.0)
    # an SC net short adds nothing to P, and its removal raises N
    n, p = leave_one_out(np.array([100.0]), np.array([150.0]), np.array([0.0]), np.array([30.0]))
    assert (n[0], p[0]) == (130.0, 150.0)


def test_spearman_of_a_constant_is_nan():
    assert np.isnan(spearman(np.zeros(5), np.arange(5.0)))
    assert spearman(np.arange(5.0), -np.arange(5.0)) == pytest.approx(-1)


def test_within_month_perm_detects_a_planted_negative_association():
    rng = np.random.default_rng(0)
    month = np.repeat(np.arange(6), 30)
    c = rng.normal(size=month.size)
    u = -c + 0.3 * rng.normal(size=month.size)
    rho, p = within_month_perm(u, c, month, n_perm=300, seed=1)
    assert rho < -0.8 and p < 0.01
    rho0, p0 = within_month_perm(rng.normal(size=month.size), c, month, n_perm=300, seed=1)
    assert p0 > 0.05
