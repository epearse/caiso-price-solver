# Balanced books: which pairs, how stable, and whether they follow prices (BP1-01)

CAISO day-ahead market, calendar 2025. Follow-up item BP1-01 of the bidder-pattern
write-up (`docs/bidder_patterns.md`, pattern 1: participants whose virtual supply and
demand largely cancel). Tracked in caisopeia #1879.

> **Identification policy (BP-07, decided by the PI 2026-12-09).** Only trading hubs
> and load aggregation points may be named, and only with the measurement behind the
> name. This document names the two that BP4 identified. Every other location is a
> masked number. Participant codes are the public feed's pseudonyms, and no participant
> is named. Nothing here clears anyone: "no price response detected" is not a finding
> that a book is innocent.

**Run.** `.venv/bin/python src/analysis/bp1_offsetting.py` takes about 3 minutes, with
about 5 GB resident and a 12.5 GB peak footprint. It writes four gitignored files to
`data/derived/bp1/`: the pair book, one row per participant, one row per month-to-month
transition, and a summary JSON. Inputs:
- BP-09's `location_pairs_2025_cleared_holders.parquet` and offset checkpoints;
- BP-01's `da_rt_spread_2025/`;
- caisopeia's `cb_bid_node_crosswalk_2025.parquet` (set `CAISOPEIA` if it is not at
  `~/source/energy/caisopeia`). Only accepted links are used (`link_basis` is
  `support_signature` or `mw_correlation`, as in BP2).

The rules in `tests/test_bp1_offsetting.py` run on hand-built books.

## Who counts as balanced

A participant is **balanced** if its annual offsetting share is above 90 % on the
cleared basis. The offsetting share is 2 × Σ offset / Σ gross: the part of its supply
matched by its own demand in the same hour. This is `bidder_patterns.participant_summary`'s
`off_itm`, read from BP-09's monthly checkpoints, whose numerator equals the pair
table's total.

| | |
|---|---:|
| Balanced participants | **43** (9 of them above 99 %) |
| Their share of all cleared virtual MWh | 52.7 % (54.0 million MWh gross) |
| Participants excluded because they cleared nothing | 2 |

**42 or 43.** The 43 here is measured on BP-09's checkpoints, which judge bids at the
system price. BP1-05 (`docs/bp1_05_distribution.md`) reproduces these 43 shares exactly
on the system price. At each location's own price there are **42**: the 43rd, 866816
(this item's one `thin` participant), falls from 94.5 % to 89.6 %. The bidder-pattern
write-up's 42 was a different count that happened to match. It was on the system price,
from a histogram that differs from BP1-05's system-price arm in nearly every bin, and
that difference was not traced. The tables below keep the 43 on BP-09's basis.

## Three book shapes

What a "pair" means depends on how the book is built, so results are split by shape.
Thresholds were set before looking at the data. A participant's shape is the number of
pairs it needs to reach half its offsetting volume:

| Shape | Pairs for half the book | Participants | Gross MWh | Share of balanced gross | Largest pair is the BP4 pair |
|---|---|---:|---:|---:|---:|
| Concentrated | 5 or fewer | 13 | 22.2 M | 41.0 % | 11 |
| Middle | 6 to 99 | 14 | 13.9 M | 25.7 % | 6 |
| Ladder | 100 or more | 16 | 18.0 M | 33.3 % | 1 |

The **BP4 pair** is selling at the PG&E load point (878911, DLAP_PGAE-APND) and buying
at the NP15 on-peak hub (695510, TH_NP15_GEN_ONPEAK-APND). It is the largest pair for
18 of the 43. At the other end, two ladders each hold about 3 million distinct pairs.

## Stability: does the book keep the same pairs?

For each pair of calendar-consecutive active months, **overlap** = Σ over pairs of the
smaller of the two months' shares. 1 means the same book; 0 means no pair in common.

- `fixed`: median overlap is 0.5 or more.
- `shifting`: median overlap is below 0.5.
- `thin`: fewer than 3 active months.

| Shape | fixed | shifting | thin | Median of the median overlap |
|---|---:|---:|---:|---:|
| Concentrated | 12 | 1 | 0 | 0.81 |
| Middle | 7 | 6 | 1 | 0.60 |
| Ladder | 9 | 7 | 0 | 0.54 |
| **All** | **28** | **14** | **1** | |

The split is soft. At thresholds of 0.4 / 0.5 / 0.6 / 0.7, the `fixed` count is
33 / 28 / 20 / 15, because many participants sit between 0.5 and 0.6. For a ladder,
pair-level overlap is a weak measure: the same strategy spread over thousands of
locations can swap pairs month to month and still be the same strategy.

## Price response: does the book move toward pairs that paid?

A virtual supply at location a earns DA_a − RT_a per MWh, and a virtual demand at b
earns RT_b − DA_b. So a pair (sell a, buy b) earns **p = s_a − s_b**, where s is BP-01's
day-ahead minus real-time spread. Here s is averaged over all hours of the Pacific
month.

For each month-to-month transition, on pairs with both legs named:

  **R_prior = Σ over pairs of (share next month − share this month) × p this month**

R_prior is positive when the book moved toward the pairs that paid this month.

The test is a permutation test. This month's pair spreads are shuffled across the
transition's pairs and the mean R_prior is recomputed. Books of up to 50,000 named pairs
get 2,000 shuffles; larger books get 200.

The rule, set before the run: **moves with prices** if the mean R_prior is above 0 and
the one-sided p is below 0.05.

**Results.** 42 participants were tested; one is `thin`.

| Shape | Tested | Moves with prices | Borderline | None detected |
|---|---:|---:|---:|---:|
| Concentrated | 13 | **0** | 0 | 13 |
| Middle | 13 | 4 | 1 | 8 |
| Ladder | 16 | **7** | 0 | 9 |
| **All** | **42** | **11** | **1** | **30** |

- The 11 are the same under two random seeds (1879 and 7). They hold 37.2 % of
  balanced gross MWh.
- Under Benjamini–Hochberg, 9 survive at q = 0.05 and 10 at q = 0.10. If no participant
  responded to prices, about 2 of 42 would pass by chance.
- 638997 is **borderline**: p = 0.048 at one seed and 0.051 at the other, so it is
  counted on neither side.

**What it shows.**

- **No concentrated book follows prices.** These 13 mostly hold the BP4 pair, including
  the three above 99 % (911117, 622161, 990504). Their books stay put whatever the pair
  paid the month before. Their median overlap is 0.81, the highest of the three shapes.
  A book that does not chase the spread is the case BP1-04 is written for: whether exact
  balance is kept for the charges it avoids rather than for trading profit. That is a
  question this item raises, not a finding of intent.
- **Ladders split.** 7 of 16 tilt toward last month's winners: 754877, 739343, 208433,
  164927, 160678, 559994 and 476599. Three of them (754877, 739343, 160678) are `fixed` at the pair level, so
  `fixed` and "moves with prices" are not opposites. A ladder can keep its pairs and
  still re-weight them.
- **The same month lines up better than the prior month.** For 33 of 42, the book's
  change lines up more with that month's own spread (R_same) than with the prior
  month's. That is expected mechanically, because cleared volume follows the hours
  that clear. It is reported as a contrast, not tested, and it says nothing about
  foresight.

## Limits

1. s is an all-hours monthly mean, not weighted to the hours the pair was held. The
   holders table is monthly; hourly weighting needs node_hour.
2. 8.4 % of book MWh has an unnamed leg and is left out of the price test. Coverage is
   lowest for 104932 (55 % both named), 145570 (70 %) and 116952 (70 %).
3. Masked locations that resolve to the same `node_id` get the same spread. In some
   hours another masked location also clears at that node (#1877's
   `mw_group_envelope_violations`).
4. The 0.5 overlap threshold and the shape cut-offs were fixed in advance; the
   sensitivity above is the check on them. The number of shuffles was raised from 200
   to 2,000 for smaller books **after** a first run showed one participant's call moving
   with the seed (638997: p 0.020 or 0.080). The rule itself (the statistic, α and the
   sign condition) did not change.
5. Profit here is the gross spread. BP1-02 adds leg-by-leg P&L at location prices
   (BP-04), and BP1-04 adds charges (BP-08).

## Per participant

R_prior is in $/MWh of book. p is the one-sided permutation p-value. "Named both legs"
is the share of the participant's book MWh in which both legs have accepted names.

#### Concentrated (13)

| Participant | Offsetting | Gross MWh | Pairs for 50 % | Largest pair | Its share | Median overlap | Stability | Named both legs | R_prior $/MWh | p | Price response |
|---|---:|---:|---:|---|---:|---:|---|---:|---:|---:|---|
| 911117 | 99.9% | 256,311 | 3 | BP4 pair | 41.3% | 0.70 | fixed | 98.5% | 0.010 | 0.4278 | none detected |
| 622161 | 99.9% | 2,992,565 | 1 | BP4 pair | 56.7% | 0.75 | fixed | 100.0% | -0.074 | 0.7691 | none detected |
| 990504 | 99.4% | 1,769,797 | 1 | BP4 pair | 77.0% | 0.91 | fixed | 100.0% | -0.094 | 0.9500 | none detected |
| 118069 | 99.3% | 2,800,102 | 4 | BP4 pair | 32.3% | 0.88 | fixed | 97.5% | 0.079 | 0.1339 | none detected |
| 146219 | 98.8% | 4,003 | 1 | 160847 → 106030 | 96.3% | 0.56 | fixed | 99.8% | 1.072 | 0.2039 | none detected |
| 146301 | 98.6% | 4,562,349 | 2 | BP4 pair | 48.5% | 0.66 | fixed | 87.8% | 0.048 | 0.4243 | none detected |
| 101449 | 98.4% | 5,278 | 5 | BP4 pair | 18.7% | 0.09 | shifting | 90.2% | -1.162 | 0.8341 | none detected |
| 128095 | 98.1% | 143,585 | 1 | BP4 pair | 53.8% | 0.88 | fixed | 99.5% | 0.094 | 0.1024 | none detected |
| 122954 | 98.0% | 773,732 | 1 | BP4 pair | 77.9% | 0.90 | fixed | 99.7% | 0.016 | 0.4023 | none detected |
| 158679 | 96.3% | 4,457,040 | 1 | BP4 pair | 66.9% | 0.84 | fixed | 96.6% | 0.069 | 0.3773 | none detected |
| 960606 | 95.3% | 1,717,057 | 1 | BP4 pair | 67.0% | 0.81 | fixed | 95.5% | 0.111 | 0.2859 | none detected |
| 239638 | 93.1% | 16,325 | 1 | 575611 → 695510 | 80.2% | 0.86 | fixed | 100.0% | -0.055 | 0.5632 | none detected |
| 190212 | 90.7% | 2,656,238 | 5 | BP4 pair | 32.1% | 0.51 | fixed | 89.3% | -0.294 | 0.6492 | none detected |

#### Middle (14)

| Participant | Offsetting | Gross MWh | Pairs for 50 % | Largest pair | Its share | Median overlap | Stability | Named both legs | R_prior $/MWh | p | Price response |
|---|---:|---:|---:|---|---:|---:|---|---:|---:|---:|---|
| 188821 | 99.9% | 3,607,946 | 71 | BP4 pair | 16.2% | 0.71 | fixed | 87.3% | 0.315 | 0.0075 | **moves with prices** |
| 203536 | 98.8% | 900,906 | 13 | 575611 → 695510 | 18.1% | 0.82 | fixed | 81.6% | 0.079 | 0.2594 | none detected |
| 145570 | 98.2% | 34,971 | 46 | 208692 → 260999 | 7.3% | 0.40 | shifting | 70.2% | -0.503 | 0.9230 | none detected |
| 188853 | 97.3% | 134,606 | 6 | BP4 pair | 31.8% | 0.12 | shifting | 95.1% | -0.482 | 0.9915 | none detected |
| 469913 | 96.4% | 3,139,424 | 63 | BP4 pair | 13.4% | 0.82 | fixed | 88.7% | 0.181 | 0.0145 | **moves with prices** |
| 116952 | 96.4% | 970,475 | 75 | 157703 → 186426 | 2.9% | 0.29 | shifting | 70.4% | -0.395 | 0.9630 | none detected |
| 102600 | 95.8% | 440,979 | 83 | 157703 → 186426 | 5.6% | 0.24 | shifting | 73.3% | 0.184 | 0.2549 | none detected |
| 638997 | 95.0% | 495,789 | 20 | BP4 pair | 23.0% | 0.72 | fixed | 91.1% | 0.294 | 0.0505 | borderline (p 0.048 / 0.051) |
| 755582 | 94.7% | 1,158,249 | 26 | BP4 pair | 10.3% | 0.60 | fixed | 84.3% | 0.072 | 0.2029 | none detected |
| 866816 | 94.5% | 16,106 | 51 | 186426 → 575611 | 5.3% |  | thin | 84.5% |  |  | not tested (thin) |
| 161150 | 94.2% | 456,585 | 12 | 575611 → 695510 | 20.9% | 0.60 | fixed | 93.2% | 0.562 | 0.0299 | **moves with prices** |
| 197579 | 92.8% | 89,383 | 23 | 106858 → 715108 | 4.2% | 0.40 | shifting | 86.9% | 0.225 | 0.2249 | none detected |
| 104932 | 92.3% | 145,601 | 69 | 575611 → 695510 | 2.2% | 0.45 | shifting | 55.1% | 0.384 | 0.0510 | none detected |
| 565964 | 91.5% | 2,275,846 | 31 | BP4 pair | 4.6% | 0.61 | fixed | 93.3% | 0.154 | 0.0035 | **moves with prices** |

#### Ladder (16)

| Participant | Offsetting | Gross MWh | Pairs for 50 % | Largest pair | Its share | Median overlap | Stability | Named both legs | R_prior $/MWh | p | Price response |
|---|---:|---:|---:|---|---:|---:|---|---:|---:|---:|---|
| 770437 | 99.8% | 343,666 | 972 | 321521 → 850216 | 0.2% | 0.59 | fixed | 92.4% | -0.354 | 1.0000 | none detected |
| 160678 | 99.5% | 796,230 | 3,863 | 878911 → 140595 | 0.2% | 0.56 | fixed | 85.2% | 0.133 | 0.0005 | **moves with prices** |
| 739343 | 99.3% | 3,270,929 | 11,074 | BP4 pair | 0.9% | 0.58 | fixed | 91.9% | 0.061 | 0.0050 | **moves with prices** |
| 754877 | 99.1% | 3,822,235 | 65,737 | 186230 → 268113 | 0.1% | 0.51 | fixed | 95.7% | 0.447 | 0.0050 | **moves with prices** |
| 208433 | 98.6% | 1,096,894 | 3,190 | 208692 → 896196 | 0.1% | 0.47 | shifting | 90.4% | 0.799 | 0.0050 | **moves with prices** |
| 208221 | 98.4% | 128,740 | 250 | 494824 → 695510 | 2.2% | 0.70 | fixed | 88.2% | -0.306 | 1.0000 | none detected |
| 153443 | 97.8% | 2,784,692 | 114 | 575611 → 695510 | 1.9% | 0.65 | fixed | 100.0% | -0.108 | 0.9850 | none detected |
| 131103 | 97.6% | 307,859 | 113 | 208692 → 260999 | 3.8% | 0.48 | shifting | 81.9% | 0.085 | 0.1559 | none detected |
| 167294 | 97.3% | 479,241 | 315 | 186230 → 268113 | 1.2% | 0.62 | fixed | 96.9% | -0.289 | 1.0000 | none detected |
| 559994 | 97.1% | 576,672 | 127 | 129490 → 761029 | 3.4% | 0.35 | shifting | 73.4% | 0.483 | 0.0010 | **moves with prices** |
| 173506 | 96.2% | 874,658 | 151 | 157703 → 186426 | 2.3% | 0.25 | shifting | 75.7% | -0.344 | 0.9725 | none detected |
| 326032 | 95.9% | 244,034 | 222 | 644788 → 690566 | 0.8% | 0.72 | fixed | 73.0% | -0.199 | 0.9395 | none detected |
| 521860 | 95.5% | 2,033,912 | 15,991 | 140595 → 695510 | 0.1% | 0.32 | shifting | 93.4% | -0.170 | 1.0000 | none detected |
| 476599 | 94.2% | 39,927 | 196 | 857802 → 715108 | 1.0% | 0.06 | shifting | 82.8% | 1.318 | 0.0055 | **moves with prices** |
| 164927 | 94.1% | 978,609 | 3,023 | 575611 → 575611 | 0.5% | 0.41 | shifting | 83.5% | 0.801 | 0.0050 | **moves with prices** |
| 201335 | 90.3% | 188,648 | 668 | 312880 → 408474 | 0.2% | 0.64 | fixed | 83.1% | 0.007 | 0.4053 | none detected |
