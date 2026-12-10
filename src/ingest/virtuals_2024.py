"""2024 convergence bids and system energy price, in the same form as 2025 (BP-05,
caisopeia #1878).

The 2024 day files are not pulled again. caisopeia already holds all 366
`PUB_CB_DAM_GRP` day zips (`data/raw/pub_cb_bid/dam/2024/YYYY-MM-DD.zip`, one
PB_CB_PUBLIC_BIDS CSV each, the same columns as the 2025 shards). They are
re-packed as `.csv.gz` shards and compacted by fetch_raw's own `_compact` with the
same column conversion (`VIRTUALS_SELECT`), so the 2024 and 2025 files differ only
in year.

The 2024 system energy price comes from caisopeia's whole-grid day-ahead pull
(`data/raw/pnode/vb0_06_dam_lmp_2024.parquet`, column `Energy` = MCE), reduced the
way build_prices.build_mce reduces 2025: the largest nonzero MCE in each hour.

Writes
  data/raw/shards/cb_bid_2024/*.csv.gz          re-packed day files
  data/raw/convergence_bids_2024.parquet        (+ .vintage.json)
  data/derived/virtuals_hourly_2024.parquet     merit-order blocks, as build_virtuals
  data/derived/mce_hourly_2024.parquet          ts_gmt, mce, n_distinct_mce

    .venv/bin/python src/ingest/virtuals_2024.py [--zips DIR] [--dam-2024 FILE]
"""
from __future__ import annotations

import argparse
import gzip
import shutil
import sys
import zipfile
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import DERIVED, RAW, SHARDS  # noqa: E402
from db import connect  # noqa: E402
from fetch import fetch_raw  # noqa: E402
from fetch.fetch_raw import VIRTUALS_SELECT, _compact  # noqa: E402
from ingest.build_virtuals import make_view  # noqa: E402

CAISOPEIA = Path(__file__).resolve().parents[3] / "caisopeia"
ZIPS = CAISOPEIA / "data" / "raw" / "pub_cb_bid" / "dam" / "2024"
DAM_2024 = CAISOPEIA / "data" / "raw" / "pnode" / "vb0_06_dam_lmp_2024.parquet"
VIRTUAL_BIDS_2024 = RAW / "convergence_bids_2024.parquet"
VIRTUALS_2024 = DERIVED / "virtuals_hourly_2024.parquet"
MCE_2024 = DERIVED / "mce_hourly_2024.parquet"


def repack(zips: Path, shard_dir: Path) -> int:
    """Each day zip -> one gzip CSV shard. A shard already present is kept."""
    shard_dir.mkdir(parents=True, exist_ok=True)
    n = 0
    for z in sorted(zips.glob("2024-*.zip")):
        out = shard_dir / f"{z.stem}.csv.gz"
        if out.exists():
            continue
        with zipfile.ZipFile(z) as zf:
            names = [m for m in zf.namelist() if m.endswith(".csv")]
            if len(names) != 1:
                raise SystemExit(f"{z}: expected one CSV, found {names}")
            tmp = out.with_suffix(".gz.part")
            with zf.open(names[0]) as src, gzip.open(tmp, "wb", compresslevel=1) as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
            tmp.rename(out)
        n += 1
    return n


def mce_2024(con, dam: Path) -> None:
    con.execute(f"""
    copy (
      select ("Time" at time zone 'UTC')::timestamp as ts_gmt,
             max(Energy)                            as mce,
             count(distinct round(Energy, 5))       as n_distinct_mce
      from '{dam}'
      where Energy <> 0
      group by 1 order by 1
    ) to '{MCE_2024}' (format parquet, compression zstd)
    """)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--zips", type=Path, default=ZIPS)
    ap.add_argument("--dam-2024", type=Path, default=DAM_2024)
    a = ap.parse_args()
    shard_dir = SHARDS / "cb_bid_2024"
    print(f"re-packed {repack(a.zips, shard_dir)} day files into {shard_dir}", flush=True)
    # fetch_raw's batch of 40 day files per read put the iMac into memory warn within
    # 25 s, three launches out of three (2024 days run ~30 MB of CSV each).
    fetch_raw.BATCH = 10
    con = connect(threads=1, memory="2GB")
    con.execute("set preserve_insertion_order=false")
    _compact(con, shard_dir, VIRTUAL_BIDS_2024, VIRTUALS_SELECT, "START_DATE",
             date(2024, 1, 1), date(2024, 12, 31), distinct=True)
    make_view(con, f"'{VIRTUAL_BIDS_2024}'")
    con.execute(f"copy (select * from vblocks) to '{VIRTUALS_2024}' (format parquet, compression zstd)")
    mce_2024(con, a.dam_2024)
    for f in (VIRTUALS_2024, MCE_2024):
        print(f.name, con.execute(f"select count(*), min(ts_gmt), max(ts_gmt), count(distinct ts_gmt) "
                                  f"from '{f}'").fetchone())


if __name__ == "__main__":
    main()
