"""BP1-01 (caisopeia #1879): catalogue each balanced participant's location pairs, how
stable they are month to month, and whether the book moves toward pairs that paid.

Pattern BP1 of docs/bidder_pattern_issues.md: participants whose virtual supply and
demand largely cancel. Inputs, all read-only:
  BP-09  data/derived/location_pairs_2025_cleared_holders.parquet   pair x psc x month
         data/derived/location_pairs_2025_cleared_parts/offsets_acc_*.parquet
  BP-01  data/derived/da_rt_spread_2025/month=MM.parquet            spread = DA - RT
  BP-02  caisopeia data/processed/cb_bid_node_crosswalk_2025.parquet (CAISOPEIA env var)

Balanced: annual offsetting share on the cleared basis, 2 * sum offset / sum gross,
above 0.9 -- the same quantity as bidder_patterns.participant_summary's off_itm, read
from BP-09's offset checkpoints, whose numerator equals the pair table's total.

Stability (rules set before looking at the data):
  overlap(m, m+1) = sum_pair min(share_m, share_m+1) over calendar-consecutive active
    months: 1 = identical book, 0 = no pair in common.
  thin      fewer than 3 active months, or no consecutive pair of months
  fixed     median overlap >= 0.5 (sensitivity at 0.4-0.7 reported beside it)
  shifting  otherwise

Price response (rule set before the run, 2026-12-10):
  pair spread p(pair, m) = s(sell, m) - s(buy, m), $/MWh, s = unweighted mean of
    spread_lmp over the Pacific month's hours at the leg's crosswalk node_id. A virtual
    supply at a earns DA_a - RT_a; a virtual demand at b earns RT_b - DA_b.
  R_prior(m -> m+1) = sum_pair (share_m+1 - share_m) * p(pair, m), over pairs with both
    legs named and priced, shares renormalised over those pairs. R_prior > 0: the book
    moved toward last month's winners. R_same uses p(pair, m+1): a contrast, not a test.
  Null: p(., m) permuted across the transition's pairs, N_PERM_SMALL draws for books
    of <= SMALL_BOOK named pairs and N_PERM above it; one-sided
    p = (1 + #{null mean >= observed mean}) / (1 + N_PERM).
  'moves with prices' iff mean R_prior > 0 and p < ALPHA; otherwise 'no price response
    detected' -- never 'fixed' or cleared.
  book_shape: concentrated if <= 5 pairs make half the book, ladder if >= 100.

Locations stay masked numbers in the outputs (BP-07); participant codes are the feed's
pseudonyms. Nothing here clears a participant.

Run:  .venv/bin/python src/analysis/bp1_offsetting.py     (~3 min, ~6 GB resident)
Outputs (data/derived/bp1, gitignored):
  bp1_01_pair_book_2025.parquet      psc x ordered pair, annual MWh and share
  bp1_01_participants_2025.parquet   one row per balanced participant
  bp1_01_transitions_2025.parquet    psc x consecutive month pair: overlap, R_prior, R_same
  bp1_01_summary_2025.json
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DERIVED = ROOT / "data" / "derived"
HOLDERS = DERIVED / "location_pairs_2025_cleared_holders.parquet"
OFFSETS = DERIVED / "location_pairs_2025_cleared_parts"
SPREAD = DERIVED / "da_rt_spread_2025"
CAISOPEIA = Path(os.environ.get("CAISOPEIA", Path.home() / "source/energy/caisopeia"))
XWALK = CAISOPEIA / "data/processed/cb_bid_node_crosswalk_2025.parquet"
# Same filter as bp2_v172906: since caisopeia #1877 node_id is filled exactly where a
# link is accepted, by the support signature or by the MW-correlation resolver.
ACCEPTED = ("support_signature", "mw_correlation")
OUT = DERIVED / "bp1"

BALANCED = 0.9
THRESH = 0.5
SENS = (0.4, 0.5, 0.6, 0.7)
CONCENTRATED_MAX, LADDER_MIN = 5, 100
N_PERM, ALPHA = 200, 0.05
SEED = int(os.environ.get("BP1_SEED", 1879))   # override only to check seed stability
# 200 draws left one participant's call seed-dependent (p 0.020 vs 0.080 on two
# streams, 2026-12-10). Books up to SMALL_BOOK named pairs get N_PERM_SMALL draws;
# the ladders above it all sit at the 1/201 floor, where 200 draws decide nothing.
N_PERM_SMALL, SMALL_BOOK = 2000, 50_000
MONTHS = [f"2025-{m:02d}" for m in range(1, 13)]


# ---------------------------------------------------------------- pure rules

def consecutive(months: list[str]) -> list[tuple[str, str]]:
    """Calendar-consecutive pairs among active months ('YYYY-MM')."""
    idx = {m: i for i, m in enumerate(MONTHS)}
    act = sorted(m for m in months if m in idx)
    return [(a, b) for a, b in zip(act, act[1:]) if idx[b] == idx[a] + 1]


def overlap(s0: np.ndarray, s1: np.ndarray) -> float:
    """sum min(share) of two books aligned on the same pairs (each sums to 1)."""
    return float(np.minimum(s0, s1).sum())


def classify_structure(active_months: int, transitions: int, overlap_median: float,
                       thresh: float = THRESH) -> str:
    if active_months < 3 or transitions == 0:
        return "thin"
    return "fixed" if overlap_median >= thresh else "shifting"


def book_shape(pairs_50pct: float) -> str:
    if pairs_50pct <= CONCENTRATED_MAX:
        return "concentrated"
    return "ladder" if pairs_50pct >= LADDER_MIN else "middle"


def reallocation(mwh0: np.ndarray, mwh1: np.ndarray, p: np.ndarray) -> float:
    """sum (share_1 - share_0) * p, shares renormalised over the given pairs."""
    d = mwh1 / mwh1.sum() - mwh0 / mwh0.sum()
    return float(d @ p)


def permutation_test(trans: list[tuple[np.ndarray, np.ndarray]], n_perm: int = N_PERM,
                     seed: int = SEED) -> tuple[float, float]:
    """trans: (d, p) per transition, d = share change, p = prior-month pair spread.
    Returns (mean R over transitions, one-sided permutation p-value)."""
    rng = np.random.default_rng(seed)
    obs = float(np.mean([d @ p for d, p in trans]))
    null = np.zeros(n_perm)
    for d, p in trans:
        for k in range(n_perm):
            null[k] += d @ rng.permutation(p)
    null /= len(trans)
    return obs, (1 + int((null >= obs).sum())) / (1 + n_perm)


def price_response(mean_r: float, pval: float, alpha: float = ALPHA) -> str:
    return "moves with prices" if (mean_r > 0 and pval < alpha) else "no price response detected"


def pacific_month(ts_gmt: pd.Series) -> pd.Series:
    pt = ts_gmt.dt.tz_localize("UTC").dt.tz_convert("America/Los_Angeles")
    return pt.dt.year.astype(str) + "-" + pt.dt.month.astype(str).str.zfill(2)


# ---------------------------------------------------------------- build

def node_month_spread() -> pd.DataFrame:
    """(node, month, s): mean spread_lmp over the Pacific month's hours."""
    parts = []
    for f in sorted(SPREAD.glob("*.parquet")):
        sp = pd.read_parquet(f, columns=["ts_gmt", "node", "spread_lmp"])
        sp["month"] = pacific_month(sp.ts_gmt)
        parts.append(sp.groupby(["node", "month"], as_index=False)
                       .agg(s_sum=("spread_lmp", "sum"), n=("spread_lmp", "count")))
    # a Pacific month straddles two UTC partitions at its first hours: re-aggregate
    ms = pd.concat(parts).groupby(["node", "month"], as_index=False)[["s_sum", "n"]].sum()
    ms["s"] = ms.s_sum / ms.n
    return ms[["node", "month", "s"]]


def stability(con) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    off = con.sql(f"""select psc, sum(offset_mwh) offset_mwh, sum(gross_mwh) gross_mwh,
                         2*sum(offset_mwh)/nullif(sum(gross_mwh),0) off_share
                      from '{OFFSETS}/offsets_acc_*.parquet' group by 1""").df()
    bal = off[off.off_share > BALANCED].copy()
    con.register("bal", bal[["psc"]])
    con.sql(f"""create table hb as select h.* from '{HOLDERS}' h join bal using (psc)""")
    acc = ", ".join(f"'{a}'" for a in ACCEPTED)
    con.sql(f"""create table xw as select pseudo_node_id node, node_id from '{XWALK}'
                where node_id is not null and link_basis in ({acc})""")

    book = con.sql("""
        with p as (select psc, sell_node, buy_node, sum(mwh) mwh, sum(mwh_min) mwh_min,
                          sum(hours) as hours, count(distinct month) as months
                   from hb group by all having sum(mwh) > 1e-9)
        select p.*, mwh / sum(mwh) over (partition by psc) share,
               sell_node = buy_node self_pair, xs.node_id sell_id, xb.node_id buy_id
        from p left join xw xs on xs.node = p.sell_node left join xw xb on xb.node = p.buy_node
        """).df()
    book = book.sort_values(["psc", "mwh", "sell_node", "buy_node"],
                            ascending=[True, False, True, True])
    book["rank"] = book.groupby("psc").cumcount() + 1
    book["cum_share"] = book.groupby("psc").share.cumsum()
    book["core"] = (book.cum_share - book.share) < 0.5
    rev = book.set_index(["psc", "sell_node", "buy_node"]).mwh
    key = list(zip(book.psc, book.buy_node, book.sell_node))
    book["reverse_mwh"] = np.where(book.self_pair, np.nan, rev.reindex(key).fillna(0).to_numpy())
    book["both_named"] = book.sell_id.notna() & book.buy_id.notna()
    book["one_named"] = book.sell_id.notna() ^ book.buy_id.notna()

    mon = con.sql("""select psc, month, sell_node, buy_node, sum(mwh) mwh
                     from hb group by all having sum(mwh) > 1e-9""").df()
    mon["share"] = mon.mwh / mon.groupby(["psc", "month"]).mwh.transform("sum")
    core = book.loc[book.core, ["psc", "sell_node", "buy_node"]].assign(is_core=True)
    mon = mon.merge(core, how="left", on=["psc", "sell_node", "buy_node"])
    mon["is_core"] = mon.is_core.fillna(False).astype(bool)
    top = book[book["rank"] == 1].set_index("psc")[["sell_node", "buy_node"]]

    rows, trans = [], []
    for psc, g in mon.groupby("psc"):
        months = sorted(g.month.unique())
        s = g.pivot_table(index=["sell_node", "buy_node"], columns="month", values="share",
                          aggfunc="sum", fill_value=0.0)
        ov = []
        for m0, m1 in consecutive(months):
            o = overlap(s[m0].to_numpy(), s[m1].to_numpy())
            ov.append(o)
            trans.append({"psc": psc, "month_from": m0, "month_to": m1, "overlap": o})
        retention = g[g.is_core].groupby("month").share.sum().reindex(months, fill_value=0)
        t = top.loc[psc]
        mtop = g.sort_values("share", ascending=False).groupby("month").head(1)
        rows.append({"psc": psc, "active_months": len(months), "transitions": len(ov),
                     "overlap_median": float(np.median(ov)) if ov else np.nan,
                     "overlap_min": float(np.min(ov)) if ov else np.nan,
                     "core_retention_median": float(retention.median()),
                     "core_retention_min": float(retention.min()),
                     "top_pair_months": float(((mtop.sell_node == t.sell_node)
                                               & (mtop.buy_node == t.buy_node)).mean())})
    st = pd.DataFrame(rows)

    def conc(b: pd.DataFrame) -> pd.Series:
        return pd.Series({
            "pairs": len(b),
            "pairs_50pct": int((b.cum_share < 0.5).sum() + 1),
            "pairs_90pct": int((b.cum_share < 0.9).sum() + 1),
            "effective_pairs": 1.0 / float((b.share ** 2).sum()),
            "top_sell": int(b.sell_node.iloc[0]), "top_buy": int(b.buy_node.iloc[0]),
            "top_share": float(b.share.iloc[0]),
            "self_share": float(b.loc[b.self_pair, "share"].sum()),
            "two_way_share": float(b.loc[~b.self_pair, ["mwh", "reverse_mwh"]].min(axis=1).sum()
                                   / b.mwh.sum()),
            "named_both_share": float(b.loc[b.both_named, "share"].sum()),
            "named_one_share": float(b.loc[b.one_named, "share"].sum()),
        })
    pp = book.groupby("psc").apply(conc, include_groups=False).reset_index()
    pp = bal.merge(pp, on="psc").merge(st, on="psc")
    for t in SENS:
        pp[f"fixed_at_{t}"] = pp.overlap_median >= t
    pp["structure"] = [classify_structure(a, n, o) for a, n, o in
                       zip(pp.active_months, pp.transitions, pp.overlap_median)]
    pp["book_shape"] = pp.pairs_50pct.map(book_shape)
    return off, pp, book, pd.DataFrame(trans)


def prices(con, ms: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Per participant: R_prior / R_same per transition and the permutation test."""
    named = con.sql("""select h.psc, h.month, xs.node_id a, xb.node_id b, sum(h.mwh) mwh
                       from hb h join xw xs on xs.node = h.sell_node
                                 join xw xb on xb.node = h.buy_node
                       group by all having sum(h.mwh) > 1e-9""").df()
    sm = ms.pivot(index="node", columns="month", values="s")
    rows, trans = [], []
    for psc, g in named.groupby("psc"):
        w = g.pivot_table(index=["a", "b"], columns="month", values="mwh",
                          aggfunc="sum", fill_value=0.0)
        a = w.index.get_level_values("a"); b = w.index.get_level_values("b")
        tt = []
        for m0, m1 in consecutive([m for m in w.columns if w[m].sum() > 0]):
            p0 = sm[m0].reindex(a).to_numpy() - sm[m0].reindex(b).to_numpy()
            p1 = sm[m1].reindex(a).to_numpy() - sm[m1].reindex(b).to_numpy()
            keep = ((w[m0] > 0) | (w[m1] > 0)).to_numpy() & ~np.isnan(p0) & ~np.isnan(p1)
            x0, x1 = w[m0].to_numpy()[keep], w[m1].to_numpy()[keep]
            if x0.sum() == 0 or x1.sum() == 0:
                continue
            d = x1 / x1.sum() - x0 / x0.sum()
            tt.append((d, p0[keep]))
            trans.append({"psc": psc, "month_from": m0, "month_to": m1,
                          "r_prior": float(d @ p0[keep]), "r_same": float(d @ p1[keep]),
                          "priced_pairs": int(keep.sum())})
        if not tt:
            rows.append({"psc": psc, "price_transitions": 0}); continue
        n_perm = N_PERM_SMALL if len(w) <= SMALL_BOOK else N_PERM
        mean_r, pval = permutation_test(tt, n_perm=n_perm)
        rs =[t for t in trans if t["psc"] == psc]
        rows.append({"psc": psc, "price_transitions": len(tt), "r_prior_mean": mean_r,
                     "r_prior_pos_share": float(np.mean([t["r_prior"] > 0 for t in rs])),
                     "r_same_mean": float(np.mean([t["r_same"] for t in rs])),
                     "p_perm": pval, "n_perm": n_perm, "price_response": price_response(mean_r, pval)})
        print(f"psc {psc}: {len(w)} named pairs, {len(tt)} transitions", file=sys.stderr,
              flush=True)
    return pd.DataFrame(rows), pd.DataFrame(trans)


def bh_count(p: np.ndarray, q: float) -> int:
    """Benjamini-Hochberg rejections at level q."""
    p = np.sort(p[~np.isnan(p)]); n = len(p)
    hit = [i + 1 for i in range(n) if p[i] <= q * (i + 1) / n]
    return max(hit) if hit else 0


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.sql("set threads=2; set memory_limit='3GB'")
    off, pp, book, tr_st = stability(con)
    pr, tr_pr = prices(con, node_month_spread())
    pp = pp.merge(pr, on="psc", how="left").sort_values("off_share", ascending=False)
    tr = tr_st.merge(tr_pr, on=["psc", "month_from", "month_to"], how="left")

    book.to_parquet(OUT / "bp1_01_pair_book_2025.parquet", index=False)
    pp.to_parquet(OUT / "bp1_01_participants_2025.parquet", index=False)
    tr.to_parquet(OUT / "bp1_01_transitions_2025.parquet", index=False)
    tested = pp[pp.price_transitions.fillna(0) > 0]
    moving = tested[tested.price_response == "moves with prices"]
    summ = {
        "balanced_threshold": BALANCED, "participants": int(len(pp)),
        "zero_gross_excluded": int(off.off_share.isna().sum()),
        "participants_above_99pct": int((pp.off_share > 0.99).sum()),
        "gross_share_of_market": float(pp.gross_mwh.sum() / off.gross_mwh.sum()),
        "structure_counts": pp.structure.value_counts().to_dict(),
        "fixed_counts_by_threshold": {str(t): int(pp[f"fixed_at_{t}"].sum()) for t in SENS},
        "book_shape_counts": pp.book_shape.value_counts().to_dict(),
        "book_named_both_share": float((book.mwh * book.both_named).sum() / book.mwh.sum()),
        "book_named_one_share": float((book.mwh * book.one_named).sum() / book.mwh.sum()),
        "price_tested": int(len(tested)),
        "moves_with_prices": int(len(moving)),
        "moves_by_shape": moving.book_shape.value_counts().to_dict(),
        "moves_by_structure": moving.structure.value_counts().to_dict(),
        "moves_gross_share_of_balanced": float(moving.gross_mwh.sum() / pp.gross_mwh.sum()),
        "bh_q05": bh_count(tested.p_perm.to_numpy(), 0.05),
        "bh_q10": bh_count(tested.p_perm.to_numpy(), 0.10),
        "r_same_above_r_prior": int((tested.r_same_mean > tested.r_prior_mean).sum()),
        "n_perm": N_PERM, "n_perm_small": N_PERM_SMALL, "small_book_pairs": SMALL_BOOK,
        "alpha": ALPHA, "seed": SEED,
        "inputs": {"holders": str(HOLDERS.relative_to(ROOT)), "spread": str(SPREAD.relative_to(ROOT)),
                   "crosswalk": "caisopeia data/processed/cb_bid_node_crosswalk_2025.parquet",
                   "link_basis": list(ACCEPTED)},
    }
    (OUT / "bp1_01_summary_2025.json").write_text(json.dumps(summ, indent=1, default=str))
    print(json.dumps(summ, indent=1, default=str))
    pd.set_option("display.width", 250)
    cols = ["psc", "off_share", "gross_mwh", "book_shape", "structure", "pairs", "pairs_50pct",
            "effective_pairs", "top_sell", "top_buy", "top_share", "active_months",
            "overlap_median", "top_pair_months", "named_both_share", "price_transitions",
            "r_prior_mean", "r_same_mean", "p_perm", "price_response"]
    print(pp[cols].round(3).to_string(index=False))


if __name__ == "__main__":
    main()
