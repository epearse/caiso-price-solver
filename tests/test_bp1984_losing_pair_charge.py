"""caisopeia #1984: the obligation counterfactuals for a pair and its legs, on hand-built
inputs."""
import pathlib
import sys

import numpy as np
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
from analysis.bp1984_losing_pair_charge import (counterfactuals, label,  # noqa: E402
                                                 obligation, statement)


def test_obligation_is_the_tariff_share_of_the_pot():
    # x = 10 of P = 10 + 30, pot N = 20 -> 10 * 20 / 40
    assert obligation(np.array([10.0]), np.array([30.0]), np.array([20.0]))[0] == 5.0
    # net short or flat owes nothing
    assert obligation(np.array([-4.0, 0.0]), np.array([30.0, 0.0]),
                      np.array([20.0, 0.0])).tolist() == [0.0, 0.0]


def test_removing_a_whole_pair_never_moves_the_obligation():
    rng = np.random.default_rng(1984)
    S, D = rng.uniform(0, 100, 500), rng.uniform(0, 100, 500)
    v = np.minimum(S, D) * rng.uniform(0, 1, 500)
    cf = counterfactuals(S, D, rng.uniform(-200, 200, 500), rng.uniform(0, 300, 500), v)
    assert np.abs(cf["pair"] - cf["actual"]).max() < 1e-9


def test_a_demand_leg_cancels_the_charge_its_supply_would_owe():
    # balanced book, 10 MW pair; others: P = 30, raw net = +20
    S, D, v = np.array([50.0]), np.array([50.0]), np.array([10.0])
    cf = counterfactuals(S, D, np.array([20.0]), np.array([30.0]), v)
    assert cf["actual"][0] == 0.0
    assert cf["dem_pot"][0] == pytest.approx(10 * 20 / 40)      # pot held at 20
    assert cf["dem_lr"][0] == pytest.approx(10 * 30 / 40)       # pot rises to 30
    assert cf["sup_pot"][0] == 0.0                              # net short: nothing owed


def test_statement_compares_loss_with_charge():
    assert statement(-100.0, 150.0) == "charge cancelled exceeds loss"
    assert statement(-100.0, 0.0) == "loss exceeds charge cancelled"
    assert statement(5.0, 0.0) == "no loss"


def test_labels_follow_bp07():
    assert label("TH_NP15_GEN_ONPEAK-APND", 695510) == "TH_NP15_GEN_ONPEAK"
    assert label("DLAP_PGAE-APND", 878911) == "DLAP_PGAE"
    assert label("POD_SOMEPLANT_1_UNIT-APND", 123) == "123"
    assert label(None, 7) == "7"
