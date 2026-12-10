"""Per-participant virtual-bid summary behind docs/bidder_patterns.md.

For every virtual participant (PSEUDO_SC_ID) over the year:
  * submitted and cleared MW on each side,
  * how much of that is offset by the participant's own bids on the other side
    in the same hour (anywhere, and at the same node),
and the chart of how participants are distributed by offsetting share.

"Cleared" is this project's estimate, judged against the hourly system energy price (MCE), not the
nodal price: a supply bid counts if its price is at or below MCE, a demand bid
if at or above. That is an approximation wherever congestion is large.

    python src/analysis/bidder_patterns.py            # tables to stdout
    python src/analysis/bidder_patterns.py --chart    # also write the system-price SVG

The write-up no longer shows this system-price chart. Its chart is BP1-05's
docs/img/bp1_05_offset_distribution.svg, drawn by bp1_05_distribution.py from each
location's own price, for 2024 and 2025. --chart is kept for comparison only.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import DERIVED  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
CHART = ROOT / "docs" / "img" / "bp1_offset_distribution.svg"
VIRTUALS = DERIVED / "virtuals_hourly.parquet"
MCE = DERIVED / "mce_hourly.parquet"


def node_hour_positions(con: duckdb.DuckDBPyConnection) -> None:
    """One row per participant x node x hour: submitted and cleared MW."""
    con.sql(f"""
        create or replace table scnh as
        select v.psc, v.pnode, v.node_type, v.ts_gmt,
               sum(case when side='supply' then mw else 0 end) s_sub,
               sum(case when side='demand' then mw else 0 end) d_sub,
               sum(case when side='supply' and price<=m.mce then mw else 0 end) s_itm,
               sum(case when side='demand' and price>=m.mce then mw else 0 end) d_itm
        from '{VIRTUALS}' v join '{MCE}' m using (ts_gmt)
        group by all""")


def participant_summary(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Offsetting share = 2 * sum_h min(supply_h, demand_h) / sum_h (supply_h + demand_h)."""
    df = con.sql("""
        with h as (
            select psc, ts_gmt, sum(s_sub) s, sum(d_sub) d, sum(s_itm) si, sum(d_itm) di,
                   sum(least(s_sub, d_sub)) same_sub, sum(least(s_itm, d_itm)) same_itm,
                   count(distinct pnode) nn
            from scnh group by 1, 2)
        select psc, count(*) n_hours, avg(nn) nodes_per_hr,
               sum(s) s_sub, sum(d) d_sub, sum(si) s_itm, sum(di) d_itm,
               2*sum(least(s, d))/sum(s+d)                  off_sub,
               2*sum(least(si, di))/nullif(sum(si+di), 0)   off_itm,
               2*sum(same_sub)/sum(s+d)                     same_node_sub,
               2*sum(same_itm)/nullif(sum(si+di), 0)        same_node_itm
        from h group by 1""").df()
    df["gross_itm"] = df.s_itm + df.d_itm
    return df


def histogram(df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """Participants and share of cleared MWh in ten offsetting-share bins."""
    d = df.dropna(subset=["off_itm"])
    bins = np.linspace(0, 1, 11)
    n, _ = np.histogram(d.off_itm, bins)
    w, _ = np.histogram(d.off_itm, bins, weights=d.gross_itm)
    return n, 100 * w / w.sum()


def write_chart(n: np.ndarray, share: np.ndarray, path: Path) -> None:
    """Two small-multiple bar charts as a static SVG (one series, one hue)."""
    W, H, L, R, T, PH, GAP = 760, 606, 64, 24, 64, 190, 78
    ink, muted, grid, fill, hi = "#191919", "#666666", "#e6e6e6", "#84b9f3", "#257de0"
    bw = (W - L - R) / 10
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
           f'font-family="-apple-system,Segoe UI,Helvetica,Arial,sans-serif" role="img" '
           f'aria-label="Distribution of virtual participants by offsetting share">',
           f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
           f'<text x="{L}" y="26" font-size="16" font-weight="600" fill="{ink}">'
           f'How much of each virtual participant\'s cleared volume offsets itself</text>',
           f'<text x="{L}" y="46" font-size="12" fill="{muted}">CAISO day-ahead 2025, '
           f'{int(n.sum())} participants. Offsetting = own supply matched by own demand, same hour.</text>']

    def panel(top: float, vals: np.ndarray, title: str, fmt, vmax: float, step: float) -> None:
        base = top + PH
        out.append(f'<text x="{L}" y="{top - 10}" font-size="12" font-weight="600" fill="{ink}">{title}</text>')
        for g in np.arange(0, vmax + 1e-9, step):
            y = base - PH * g / vmax
            out.append(f'<line x1="{L}" x2="{W - R}" y1="{y:.1f}" y2="{y:.1f}" stroke="{grid}" stroke-width="1"/>')
            out.append(f'<text x="{L - 8}" y="{y + 4:.1f}" font-size="11" text-anchor="end" fill="{muted}">{fmt(g)}</text>')
        for i, v in enumerate(vals):
            h = PH * v / vmax
            x = L + i * bw + 2
            c = hi if i == 9 else fill
            out.append(f'<path d="M{x:.1f},{base:.1f} v{-(h - 4):.1f} q0,-4 4,-4 h{bw - 12:.1f} q4,0 4,4 v{h - 4:.1f} z" fill="{c}"/>')
            if i in (0, 9):
                out.append(f'<text x="{x + (bw - 4) / 2:.1f}" y="{base - h - 6:.1f}" font-size="12" '
                           f'font-weight="600" text-anchor="middle" fill="{ink}">{fmt(v)}</text>')
        out.append(f'<line x1="{L}" x2="{W - R}" y1="{base}" y2="{base}" stroke="{muted}" stroke-width="1"/>')
        for i in range(11):
            out.append(f'<text x="{L + i * bw:.1f}" y="{base + 16}" font-size="11" text-anchor="middle" fill="{muted}">{i * 10}%</text>')

    panel(T + 22, n, "Number of participants", lambda v: f"{v:.0f}", 50, 10)
    panel(T + 22 + PH + GAP, share, "Share of all cleared virtual MWh", lambda v: f"{v:.0f}%", 50, 10)
    out.append(f'<text x="{(L + W - R) / 2}" y="{H - 14}" font-size="12" text-anchor="middle" fill="{muted}">'
               f'Offsetting share of the participant\'s cleared volume</text>')
    out.append("</svg>")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--chart", action="store_true", help=f"rewrite {CHART.relative_to(ROOT)}")
    args = ap.parse_args()
    con = duckdb.connect()
    node_hour_positions(con)
    df = participant_summary(con)
    n, share = histogram(df)
    total = df.gross_itm.sum()
    print(f"{len(df)} participants; market-wide offsetting share, cleared: "
          f"{(df.off_itm.fillna(0) * df.gross_itm).sum() / total:.3f}; "
          f"at the same node: {(df.same_node_itm.fillna(0) * df.gross_itm).sum() / total:.4f}")
    print("participants per 10% bin:", n.tolist())
    print("share of cleared MWh per bin (%):", share.round(1).tolist())
    pd.set_option("display.width", 220)
    print(df.sort_values("gross_itm", ascending=False).head(20).round(3).to_string(index=False))
    if args.chart:
        write_chart(n, share, CHART)
        print("wrote", CHART)


if __name__ == "__main__":
    main()
