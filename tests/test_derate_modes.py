"""Derate modes, the cost measure, and the browser port - on the exported bundle.

Everything here reads only `web/public/data/`, so it runs without the raw CAISO
extract or any derived table:

    python -m pytest tests

What it cannot check is anything about the full year in the two new modes; that needs
a rerun of `src/analysis/counterfactual.py --what virtual`.
"""
from __future__ import annotations

import json
import pathlib
import shutil
import sys

import numpy as np
import pandas as pd
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from analysis import cf_summary, derate_sample  # noqa: E402
from engine.clearing import (DEFAULT_DERATE_MODE, DERATE_MODES, Stack, clear,  # noqa: E402
                             delta_column, effective_stack, fit_delta, in_the_money)

BUNDLE = ROOT / "web" / "public" / "data"


@pytest.fixture(scope="module")
def hourly() -> pd.DataFrame:
    return derate_sample.hourly(BUNDLE)


@pytest.fixture(scope="module")
def summary(hourly) -> dict:
    return cf_summary.summarize(hourly)


def test_default_mode_is_physical_only():
    assert DEFAULT_DERATE_MODE == "physical_only"
    # the legacy column keeps its bare name so older tables and models still line up
    assert [delta_column(m) for m in DERATE_MODES] == [
        "delta", "delta_physical_only", "delta_symmetric"]


@pytest.mark.parametrize("mode", DERATE_MODES)
def test_with_virtuals_case_reproduces_published_price(hourly, mode):
    """Acceptance 1: every mode lands on the published MCE within the old tolerance."""
    g = hourly[hourly["mode"] == mode]
    assert len(g) == 120 and g.delta.notna().all()
    miss = (g.price_with - g.actual_mce).abs()
    assert miss.median() <= 0.03
    assert miss.max() <= 0.26


def test_all_supply_matches_published_counterfactual(hourly):
    """Acceptance 2, as far as the bundle allows: on the exported hours the legacy
    mode gives exactly the hourly numbers in the published full-year series."""
    pub = {r["ts"]: r for r in json.loads((BUNDLE / "cf_virtual.json").read_text())["series"]}
    g = hourly[hourly["mode"] == "all_supply"]
    checked = 0
    for r in g.itertuples():
        p = pub.get(str(r.ts_gmt))
        if p is None:
            continue
        checked += 1
        # the published series is rounded to 4 dp
        assert r.price_with == pytest.approx(p["price_with"], abs=5e-5)
        assert r.price_without == pytest.approx(p["price_without"], abs=5e-5)
        assert r.delta_price == pytest.approx(p["delta_price"], abs=1e-4)
    assert checked == 120


def test_sample_means_by_mode(summary):
    """Acceptance 3: the handoff's sample table."""
    got = {m: summary[m]["overall"] for m in DERATE_MODES}
    assert round(got["all_supply"]["mean"], 2) == 3.14
    assert round(got["physical_only"]["mean"], 2) == -1.53
    assert round(got["symmetric"]["mean"], 2) == -0.91
    assert round(got["physical_only"]["load_weighted_mean"], 2) == -1.07
    assert round(got["symmetric"]["load_weighted_mean"], 2) == -0.53
    assert all(got[m]["n_skipped"] == 0 for m in DERATE_MODES)


def test_engine_net_virtual_position(summary):
    """The asymmetry itself: net supply undiscounted, net demand as first modelled."""
    nv = summary["all_supply"]["net_virtual"]
    assert nv["net_supply_raw"] > 0
    assert nv["net_supply_engine"] < 0
    assert summary["physical_only"]["net_virtual"]["net_supply_engine"] == pytest.approx(
        nv["net_supply_raw"])


def _toy() -> Stack:
    return Stack(
        supply_mw=np.array([100.0, 50.0, 40.0, 60.0]),
        supply_price=np.array([10.0, 20.0, 15.0, 30.0]),
        demand_mw=np.array([120.0, 30.0, 20.0]),
        demand_price=np.array([1000.0, 25.0, 12.0]),
        supply_virtual=np.array([False, False, True, False]),
        demand_virtual=np.array([False, True, True]),
    )


def test_modes_agree_without_a_derate():
    st = _toy()
    prices = {clear(st, 1.0, m).price for m in DERATE_MODES}
    assert len(prices) == 1


@pytest.mark.parametrize("mode", DERATE_MODES)
def test_fitted_derate_balances_the_market_at_p_star(mode):
    st, p_star = _toy(), 20.0
    d = fit_delta(st, p_star, mode)
    eff = in_the_money(effective_stack(st, d, mode), p_star)
    assert eff["supply"] == pytest.approx(eff["demand"])
    # the exact tie at p* must be admitted, not lost to rounding
    assert clear(st, d, mode).price <= p_star


def test_fit_delta_formulas():
    q = in_the_money(_toy(), 20.0)
    assert (q["phys_supply"], q["virt_supply"]) == (150.0, 40.0)
    assert (q["phys_demand"], q["virt_demand"]) == (120.0, 30.0)
    assert fit_delta(_toy(), 20.0, "all_supply") == pytest.approx(150 / 190)
    assert fit_delta(_toy(), 20.0, "physical_only") == pytest.approx((150 - 40) / 150)
    assert fit_delta(_toy(), 20.0, "symmetric") == pytest.approx(120 / (190 - 30))


def test_fit_delta_guards():
    # no supply at or below the price: denominator is zero in every mode
    for m in DERATE_MODES:
        assert np.isnan(fit_delta(_toy(), 5.0, m))
    # virtual supply alone exceeds demand: physical_only would need a negative derate
    glut = Stack(np.array([10.0, 500.0]), np.array([10.0, 10.0]),
                 np.array([100.0]), np.array([1000.0]),
                 supply_virtual=np.array([False, True]), demand_virtual=np.array([False]))
    assert np.isnan(fit_delta(glut, 20.0, "physical_only"))
    # virtual demand at least as large as all supply: symmetric denominator <= 0
    vd = Stack(np.array([50.0]), np.array([10.0]),
               np.array([40.0, 60.0]), np.array([1000.0, 1000.0]),
               supply_virtual=np.array([False]), demand_virtual=np.array([False, True]))
    assert np.isnan(fit_delta(vd, 20.0, "symmetric"))
    with pytest.raises(ValueError):
        fit_delta(_toy(), 20.0, "nonsense")


def test_cost_is_weighted_by_iso_load_not_cleared_quantity():
    """Acceptance 5. Cleared quantity includes virtual demand and exports and must
    never be the weight; here it is made wildly different from load to prove it."""
    df = pd.DataFrame(dict(
        mode="physical_only", month=[1, 1, 2], opr_hr=[3, 18, 18],
        delta_price=[2.0, -4.0, 1.0],
        iso_load=[10_000.0, 30_000.0, 20_000.0],
        qty_with=[90_000.0, 1_000.0, 5.0], qty_without=[90_000.0, 1_000.0, 5.0],
    ))
    o = cf_summary.summarize(df)["physical_only"]["overall"]
    by_load = (2 * 10_000 - 4 * 30_000 + 1 * 20_000) / 60_000
    by_qty = (2 * 90_000 - 4 * 1_000 + 1 * 5) / 91_005
    assert o["load_weighted_mean"] == pytest.approx(by_load)
    assert o["load_weighted_mean"] != pytest.approx(by_qty)
    assert o["cost_usd"] == pytest.approx(2 * 10_000 - 4 * 30_000 + 1 * 20_000)
    assert o["load_mwh"] == 60_000
    assert o["mean"] == pytest.approx(-1 / 3)          # unweighted, kept alongside
    assert cf_summary.LOAD_COL == "iso_load"
    # and the cleared quantity cannot influence any reported number
    shuffled = df.assign(qty_with=df.qty_with.iloc[::-1].to_numpy())
    # (compared as JSON: a one-hour group has a NaN std, and NaN != NaN)
    assert json.dumps(cf_summary.summarize(shuffled)) == json.dumps(cf_summary.summarize(df))


def test_skipped_hours_are_counted_not_averaged():
    df = pd.DataFrame(dict(mode="symmetric", month=1, opr_hr=1,
                           delta_price=[1.0, np.nan, 3.0], iso_load=[1.0, 1.0, np.nan]))
    o = cf_summary.summarize(df)["symmetric"]["overall"]
    assert (o["n"], o["n_skipped"], o["n_with_load"]) == (2, 1, 1)
    assert o["mean"] == 2.0 and o["load_weighted_mean"] == 1.0


def test_published_sample_file_is_current():
    """cf_modes_sample.json is what the site shows; it must match a fresh computation."""
    p = BUNDLE / "cf_modes_sample.json"
    if not p.exists():
        pytest.skip("cf_modes_sample.json not written")
    pub, fresh = json.loads(p.read_text()), derate_sample.build(BUNDLE)
    for m in DERATE_MODES:
        for k in ("mean", "median", "load_weighted_mean", "share_positive", "n"):
            assert pub["modes"][m]["overall"][k] == pytest.approx(
                fresh["modes"][m]["overall"][k], abs=1e-4)


@pytest.mark.skipif(shutil.which("node") is None
                    or not (ROOT / "web" / "node_modules" / ".bin" / "tsc").exists(),
                    reason="needs node and `npm ci` in web/")
def test_typescript_engine_matches_python_in_every_mode():
    """Acceptance 4: the browser engine agrees on every exported hour, mode, scenario."""
    import verify_engine_port as v
    py, ts = v.python_prices(BUNDLE), v.typescript_prices(BUNDLE)
    assert len(py) == 120
    assert v.compare(py, ts) == []
