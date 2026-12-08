"""Merit-order clearing engine: an approximation of CAISO's DAM energy solver.

The real solver is a security-constrained unit commitment and economic dispatch over
the full network. This engine reproduces the one piece that sets the **system**
price: the intersection of the aggregate supply and demand curves built from the
submitted bid stack.

    supply(p) = MW offered at or below p        (non-decreasing in p)
    demand(p) = MW bid at or above p            (non-increasing in p)
    lambda    = smallest p where delta * supply(p) >= demand(p)

`delta` is a **supply-availability derate** in (0, 1]. Without it the engine clears
far too cheaply: on a July peak hour the raw stack offers 68 GW at or below the
actual $52.28 clearing price while only ~41 GW was really dispatched. The missing
capacity is offered but undeliverable - stranded behind transmission constraints,
held back for ancillary services, or not committed. `delta` is the single scalar
that carries all of it, fitted per hour against realised prices and then predicted
from observable conditions.

Everything the engine ignores - transmission limits, reserves co-optimisation, unit
commitment, minimum-run times - lands in the nodal basis or in a calibration residual
rather than being silently absorbed into the energy price.

Why a structural engine rather than a pure regression: removing a bidder or all the
virtual bids is a genuine *re-clear* of the curve, not the ablation of a correlated
feature. That is what makes the counterfactuals in this project causal within the
model instead of merely associational.

Derate modes
------------
The physical story behind `delta` does not apply to a convergence (virtual) bid,
which is purely financial. *What* gets scaled is therefore a modelling choice, and the
sign of the with/without-virtuals counterfactual depends on it. It is explicit:

    all_supply     delta * (phys_supply + virt_supply) = demand
                   The original behaviour. Virtual supply is derated, virtual demand
                   is not, so a trader with equal buy and sell volume looks like a net
                   buyer and removing virtuals mechanically lowers the price. Kept so
                   published numbers stay reproducible.
    physical_only  delta * phys_supply + virt_supply = demand                (default)
                   Only physical supply is derated.
    symmetric      delta * (phys_supply + virt_supply) = phys_demand + delta * virt_demand
                   Both virtual sides are scaled by the same factor.

None of these is provably right: some virtual bids do fail to clear because of
congestion at their node, on both sides, and without a network model no single scalar
is exact. `delta` must be fitted in the same mode it is cleared in (`fit_delta`).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from config import BID_CAP, BID_FLOOR

DERATE_MODES = ("all_supply", "physical_only", "symmetric")
DEFAULT_DERATE_MODE = "physical_only"
# The treatment every number published before the modes existed was computed under.
LEGACY_DERATE_MODE = "all_supply"


def check_mode(mode: str) -> str:
    if mode not in DERATE_MODES:
        raise ValueError(f"unknown derate mode {mode!r}; expected one of {DERATE_MODES}")
    return mode


def delta_column(mode: str) -> str:
    """Name of the fitted-derate column for a mode in `features_hourly.parquet`.

    The legacy mode keeps the bare name `delta`, so tables built before the modes
    existed, and everything trained on them, still line up.
    """
    return "delta" if check_mode(mode) == LEGACY_DERATE_MODE else f"delta_{mode}"


def mode_suffix(mode: str) -> str:
    """Filename suffix for per-mode derived tables; empty for the legacy mode."""
    return "" if check_mode(mode) == LEGACY_DERATE_MODE else f"_{mode}"


def _flags(arr, n: int) -> np.ndarray:
    """Virtual flags as a bool array; a stack without flags is all physical."""
    return np.zeros(n, bool) if arr is None else np.asarray(arr, bool)


@dataclass
class Stack:
    """One hour of bids, split by side. Arrays are parallel; order is irrelevant."""

    supply_mw: np.ndarray
    supply_price: np.ndarray
    demand_mw: np.ndarray
    demand_price: np.ndarray
    # Owner tags, used for leave-one-out. Same length as the *_mw arrays.
    supply_owner: np.ndarray | None = None
    demand_owner: np.ndarray | None = None
    # True for blocks contributed by virtual (convergence) bids.
    supply_virtual: np.ndarray | None = None
    demand_virtual: np.ndarray | None = None
    # RESOURCE_TYPE (GENERATOR / INTERTIE / LOAD), or VIRTUAL for convergence bids.
    supply_type: np.ndarray | None = None
    demand_type: np.ndarray | None = None

    def __post_init__(self) -> None:
        for a, b in ((self.supply_mw, self.supply_price), (self.demand_mw, self.demand_price)):
            if len(a) != len(b):
                raise ValueError("mw and price arrays must be the same length")

    def mask(self, keep_supply: np.ndarray, keep_demand: np.ndarray) -> "Stack":
        """Return a copy retaining only the blocks flagged True."""
        def sub(arr, m):
            return None if arr is None else arr[m]
        return Stack(
            self.supply_mw[keep_supply], self.supply_price[keep_supply],
            self.demand_mw[keep_demand], self.demand_price[keep_demand],
            sub(self.supply_owner, keep_supply), sub(self.demand_owner, keep_demand),
            sub(self.supply_virtual, keep_supply), sub(self.demand_virtual, keep_demand),
            sub(self.supply_type, keep_supply), sub(self.demand_type, keep_demand),
        )

    def without_virtuals(self) -> "Stack":
        ks = np.ones(len(self.supply_mw), bool) if self.supply_virtual is None else ~self.supply_virtual
        kd = np.ones(len(self.demand_mw), bool) if self.demand_virtual is None else ~self.demand_virtual
        return self.mask(ks, kd)

    def without_owner(self, owner) -> "Stack":
        ks = np.ones(len(self.supply_mw), bool) if self.supply_owner is None else self.supply_owner != owner
        kd = np.ones(len(self.demand_mw), bool) if self.demand_owner is None else self.demand_owner != owner
        return self.mask(ks, kd)


@dataclass
class Clearing:
    """Result of clearing one hour."""

    price: float
    quantity: float
    supply_at_price: float
    demand_at_price: float
    binding: str  # 'intersect' | 'supply_short' | 'demand_short'
    meta: dict = field(default_factory=dict)
    # The blocks sitting exactly at the clearing price - the marginal units that set
    # it. `marginal_side` says which curve they came from: normally supply, but a
    # steep demand step can be the binding one.
    marginal_side: str = ""
    marginal: list = field(default_factory=list)


def _cum_at_or_below(mw: np.ndarray, price: np.ndarray, grid: np.ndarray) -> np.ndarray:
    """supply(p): cumulative MW offered at or below each grid price."""
    if mw.size == 0:
        return np.zeros(len(grid))
    order = np.argsort(price, kind="stable")
    p_sorted, cum = price[order], np.cumsum(mw[order])
    idx = np.searchsorted(p_sorted, grid, side="right")
    return np.where(idx == 0, 0.0, cum[idx - 1])


def _cum_at_or_above(mw: np.ndarray, price: np.ndarray, grid: np.ndarray) -> np.ndarray:
    """demand(p): cumulative MW bid at or above each grid price."""
    if mw.size == 0:
        return np.zeros(len(grid))
    order = np.argsort(price, kind="stable")
    p_sorted, mw_sorted = price[order], mw[order]
    cum_rev = np.cumsum(mw_sorted[::-1])[::-1]
    idx = np.searchsorted(p_sorted, grid, side="left")
    return np.where(idx < len(p_sorted), cum_rev[np.minimum(idx, len(p_sorted) - 1)], 0.0)


def clear(stack: Stack, delta: float = 1.0, mode: str = DEFAULT_DERATE_MODE) -> Clearing:
    """Intersect the aggregate supply and demand curves.

    Both curves are step functions, so the crossing is evaluated only at submitted
    bid prices - the price can only change where a block enters. Ties are broken
    toward the lowest price that satisfies demand, matching the convention that the
    marginal unit sets the price. `delta` is the availability derate and `mode` says
    which blocks it scales (see the module docstring). At `delta=1` the modes agree.
    """
    check_mode(mode)
    s_mw, s_p = np.asarray(stack.supply_mw, float), np.asarray(stack.supply_price, float)
    d_mw, d_p = np.asarray(stack.demand_mw, float), np.asarray(stack.demand_price, float)

    total_demand = d_mw.sum()
    total_supply = s_mw.sum()
    if s_mw.size == 0 or d_mw.size == 0:
        return Clearing(float("nan"), 0.0, total_supply, total_demand, "empty")

    # Candidate prices: every distinct submitted price on either side.
    grid = np.unique(np.concatenate([s_p, d_p]))

    # The legacy branch keeps the original order of operations (one cumulative sum
    # over the whole side, then one multiply) so `all_supply` stays bit-identical to
    # the engine the published numbers came from.
    if mode == "all_supply":
        supply_at = _cum_at_or_below(s_mw, s_p, grid) * delta
        demand_at = _cum_at_or_above(d_mw, d_p, grid)
        effective_supply = total_supply * delta
    elif mode == "physical_only":
        sv = _flags(stack.supply_virtual, s_mw.size)
        supply_at = (_cum_at_or_below(s_mw[~sv], s_p[~sv], grid) * delta
                     + _cum_at_or_below(s_mw[sv], s_p[sv], grid))
        demand_at = _cum_at_or_above(d_mw, d_p, grid)
        effective_supply = s_mw[~sv].sum() * delta + s_mw[sv].sum()
    else:  # symmetric
        dv = _flags(stack.demand_virtual, d_mw.size)
        supply_at = _cum_at_or_below(s_mw, s_p, grid) * delta
        demand_at = (_cum_at_or_above(d_mw[~dv], d_p[~dv], grid)
                     + _cum_at_or_above(d_mw[dv], d_p[dv], grid) * delta)
        effective_supply = total_supply * delta

    # `delta` is fitted so that scaled supply equals scaled demand EXACTLY at the
    # realised price, in every mode. That makes the feasibility test a floating-point
    # knife-edge precisely where it matters most, and the answer then depends on
    # summation order. A tie means the market clears, so it is admitted explicitly
    # rather than left to rounding.
    tol = 1e-6 + np.abs(demand_at) * 1e-9
    feasible = supply_at >= demand_at - tol
    if not feasible.any():
        # Supply never catches demand: the market is short and prices at the cap.
        return Clearing(BID_CAP, float(effective_supply), float(supply_at[-1]),
                        float(demand_at[-1]), "supply_short")

    k = int(np.argmax(feasible))
    price = float(grid[k])
    if k == 0 and demand_at[0] <= 0:
        # Demand is satisfied before any economic bid is needed: price floors out.
        return Clearing(BID_FLOOR, 0.0, float(supply_at[0]), float(demand_at[0]), "demand_short")

    return Clearing(
        price=price,
        quantity=float(min(supply_at[k], demand_at[k]) if demand_at[k] > 0 else supply_at[k]),
        supply_at_price=float(supply_at[k]),
        demand_at_price=float(demand_at[k]),
        binding="intersect",
        **_marginal(stack, price),
    )


def in_the_money(stack: Stack, p_star: float) -> dict:
    """MW at or beyond a price, split physical / virtual (supply <= p, demand >= p)."""
    s_mw, s_p = np.asarray(stack.supply_mw, float), np.asarray(stack.supply_price, float)
    d_mw, d_p = np.asarray(stack.demand_mw, float), np.asarray(stack.demand_price, float)
    sv, dv = _flags(stack.supply_virtual, s_mw.size), _flags(stack.demand_virtual, d_mw.size)
    s_in, d_in = s_p <= p_star, d_p >= p_star
    return dict(
        supply=float(s_mw[s_in].sum()), demand=float(d_mw[d_in].sum()),
        phys_supply=float(s_mw[s_in & ~sv].sum()), virt_supply=float(s_mw[s_in & sv].sum()),
        phys_demand=float(d_mw[d_in & ~dv].sum()), virt_demand=float(d_mw[d_in & dv].sum()),
    )


def fit_delta(stack: Stack, p_star: float, mode: str = DEFAULT_DERATE_MODE) -> float:
    """The derate implied by the realised price `p_star`, for one mode.

    Market balance at `p_star` gives one observation of delta directly, no search:

        all_supply     delta = demand / supply
        physical_only  delta = (demand - virt_supply) / phys_supply
        symmetric      delta = phys_demand / (supply - virt_demand)

    with every term the MW at or beyond `p_star`. Returns NaN when the denominator is
    not positive or the result is negative or non-finite; callers skip those hours
    and report how many.
    """
    check_mode(mode)
    q = in_the_money(stack, p_star)
    if mode == "all_supply":
        num, den = q["demand"], q["supply"]
    elif mode == "physical_only":
        num, den = q["demand"] - q["virt_supply"], q["phys_supply"]
    else:
        num, den = q["phys_demand"], q["supply"] - q["virt_demand"]
    if not den > 0:
        return float("nan")
    d = num / den
    return float(d) if np.isfinite(d) and d >= 0 else float("nan")


def effective_stack(stack: Stack, delta: float, mode: str = DEFAULT_DERATE_MODE) -> Stack:
    """The stack as the engine sees it: block MW pre-scaled by the derate.

    For plotting and for reporting net positions. `clear()` does not go through this
    - it scales cumulative curves instead, to keep the legacy mode bit-identical.
    """
    check_mode(mode)
    s_mw, d_mw = np.asarray(stack.supply_mw, float), np.asarray(stack.demand_mw, float)
    sv, dv = _flags(stack.supply_virtual, s_mw.size), _flags(stack.demand_virtual, d_mw.size)
    if mode == "physical_only":
        s_mw = np.where(sv, s_mw, s_mw * delta)
    else:
        s_mw = s_mw * delta
        if mode == "symmetric":
            d_mw = np.where(dv, d_mw * delta, d_mw)
    return Stack(s_mw, stack.supply_price, d_mw, stack.demand_price,
                 stack.supply_owner, stack.demand_owner,
                 stack.supply_virtual, stack.demand_virtual,
                 stack.supply_type, stack.demand_type)


def _marginal(stack: Stack, price: float, tol: float = 1e-6) -> dict:
    """Identify the blocks priced exactly at the clearing price.

    These are the marginal units: the last capacity called, whose offer price *is*
    the market price. Ordinarily they sit on the supply curve; when no supply block
    matches, the price was set by a demand step instead, and that is reported rather
    than silently attributed to supply.
    """
    for side, mw, pr, own, typ in (
        ("supply", stack.supply_mw, stack.supply_price, stack.supply_owner, stack.supply_type),
        ("demand", stack.demand_mw, stack.demand_price, stack.demand_owner, stack.demand_type),
    ):
        if mw is None or len(mw) == 0:
            continue
        hit = np.abs(np.asarray(pr, float) - price) <= tol
        if not hit.any():
            continue
        out = {}
        for i in np.flatnonzero(hit):
            key = (str(own[i]) if own is not None else "?",
                   str(typ[i]) if typ is not None else "?")
            out[key] = out.get(key, 0.0) + float(mw[i])
        return dict(
            marginal_side=side,
            marginal=[dict(owner=o, res_type=t, mw=v)
                      for (o, t), v in sorted(out.items(), key=lambda r: -r[1])],
        )
    return dict(marginal_side="none", marginal=[])
