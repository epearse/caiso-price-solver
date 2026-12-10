# Virtual profit and loss by participant, location and month, 2025 (BP-04)

CAISO day-ahead market, calendar 2025. Groundwork item BP-04 of the bidder-pattern
follow-ups (`docs/bidder_pattern_issues.md`), tracked in caisopeia #1878. It feeds BP1-02
(leg-by-leg P&L of the balanced books) and BP1-03 (#1879).

> **Identification policy (BP-07).** Only trading hubs and load aggregation points are
> named. Every other location is a masked number. Participant codes are the public feed's
> pseudonyms. A tail below is a **screen, not a finding**: a sustained loss or gain says
> where to look. Being in neither tail clears no one.

**Run.** `.venv/bin/python src/analysis/participant_pnl.py` takes about 10 seconds
(DuckDB, 3.5 GB peak). Outputs go to `data/derived/bp4_pnl/` (gitignored):
- `pnl_participant_location_month_2025.parquet`: the one table the Done-when asks for.
  One row per participant × location × month, with P&L by side (supply, demand) and by
  price component (LMP, energy, congestion, loss).
- `pnl_participant_month_2025.parquet` and `pnl_participants_2025.parquet`: roll-ups.
- `pnl_location_tails_2025.parquet`: the location rows that meet a tail rule.
- `pnl_summary_2025.json`: the reconciliation and the tail counts.

`tests/test_participant_pnl.py` checks the sign convention, the tail rule, the tolerance,
and the build on a hand-built hour.

## How P&L is computed

A virtual supply of q MW cleared at location n in hour h sells at the day-ahead price and
buys back at the real-time (FMM) price: it earns **q × (DA − RT)**. A virtual demand
earns **q × (RT − DA)** (CAISO tariff §11.3). The cleared MW are BP-03's reconstruction
at each location's own price (`nodal_clearing_2025.parquet`). DA − RT is BP-01's
`spread_*`, split into energy (MCE), congestion (MCC) and loss (MCL).

The 96 unnamed pseudo-locations (6.3 M of 96.0 M cleared MWh) have no location price.
The energy component is the same at every node in an hour, so they are priced on energy
alone. Their congestion and loss are **unknown, not zero**, and their LMP P&L is left
null. Every named location-hour found a price.

Per-side P&L cannot be read off published awards. caisopeia #1095 found each side's
feasible interval $1,504 M wide in 2024. So the supply/demand split rests on BP-03's
reconstruction. Its stated error: 97.8 % of named node-hours are within 0.1 MW of
published net awards, with a 4.3 % relative absolute error.

## Reconciliation to the market monitor

The reference and the ±10 % tolerance were fixed before the run. DMM, *2025 Annual Report
on Market Issues and Performance* (June 2026), Table 14.1, p. 286, before bid cost
recovery (BCR):

| | DMM, before BCR | This estimate | Ratio |
|---|---:|---:|---:|
| Virtual supply | +$92.65 M | +$86.91 M | 0.938 |
| Virtual demand | −$12.12 M | −$12.56 M | 1.036 |
| **Net** | **+$80.53 M** | **+$74.35 M** | **0.923** |

**Within tolerance, but near its edge:** the estimate is 7.7 % below DMM's figure.
Part of the gap is structural. The unnamed locations carry only their energy component
(+$3.04 M), and their congestion is unknown. The rest is BP-03's clearing error. DMM's
$21.98 M of BCR, all of it charged to virtual supply, is outside this table; BP-08 models
it.

**By component, named locations only:** LMP +$71.31 M = energy +$19.11 M + congestion
**+$54.36 M** + loss −$2.17 M. Congestion is three quarters of virtual profit in 2025.

**A cross-check, not a reconciliation.** caisopeia's
`con1726_bidder_cross_census_2025.parquet` also carries per-participant LMP P&L, but on
a narrower scope: crossed node-hours only, 25.3 M cleared MWh against 96.0 M here. Over
the 162 participants in both, the two correlate at 0.79 and agree in sign for 77 %. The
scopes differ, so the totals do not compare.

## Both tails

The rule was set before the run, and it measures persistence rather than ranking by
profit:
- a participant (or participant × location with at least 10,000 MWh cleared) needs at
  least 6 active months;
- **sustained loss**: net negative in at least 75 % of active months, and negative for
  the year;
- **sustained gain**: the mirror image.

| | Participants | Participant × location rows |
|---|---:|---:|
| Sustained loss | **6** | 94 (33 participants) |
| Sustained gain | 70 | 312 (61 participants) |
| Neither | 86 | |

**Losses are rare at the participant level and common at the location level.** 93 of
the 94 location-level sustained losses belong to participants that are **profitable for
the year**. Those 32 participants keep a losing leg for at least 6 months while the rest
of the book pays. The losing legs sum to −$6.65 M, and only 28 % of that is congestion.
A leg held at a steady loss inside a profitable book is the shape the write-up calls "a
position paid for elsewhere". BP1-02 tests whether the paired leg is what pays for it.
It is not, by itself, evidence of anything.

**The gain tail is wide because the market made money.** 70 participants gained in at
least 75 % of their months. Together they take 87 % of all positive P&L. Persistence
alone does not separate an advantage from a market that paid virtual supply most months.
Size is shown as context, not as a new threshold:
- the market averages $0.74 per cleared MWh (named-location LMP P&L over all cleared MWh);
- the gain tail's median is $0.96/MWh, with an interquartile range of $0.51–$1.79;
- 26 of the 70 earn more than twice the market rate.

**Cross-reference to BP1.** 476599, one of the 7 ladders that move toward last month's
paying pairs (`docs/bp1_offsetting.md`), lost money in all 6 of its active months:
−$71,619, almost all on the demand leg. Chasing last month's winners and losing anyway
fits a book traded for something other than the spread. It is a lead for BP1-02, not a
finding.

## Limits

1. The supply/demand split is BP-03's reconstruction. Only the net per node-hour is pinned
   by published awards.
2. Unnamed locations: congestion and loss are unknown. They carry +$3.04 M of energy P&L.
3. RT is the FMM price, as BP-01 built it. Settlement detail beyond §11.3, such as
   rounding and price corrections, is not modelled.
4. The 7.7 % shortfall against DMM has not been split between clearing error and
   unpriced congestion. It is stated rather than tuned away.
5. A tail is a screen. Its thresholds (6 months, 75 %, 10,000 MWh) were set before the
   run and have not been tuned.

## Tables
#### Participants with sustained losses (6)

| Participant | Cleared MWh | Net P&L | Supply leg | Demand leg | $/MWh | Losing months / active |
|---|---:|---:|---:|---:|---:|---:|
| 476599 | 40,372 | $-71,619 | $-3,934 | $-67,685 | -1.77 | 6 / 6 |
| 101449 | 5,290 | $-19,856 | $3,100 | $-22,956 | -3.75 | 6 / 6 |
| 566810 | 8,074 | $-28,674 | $-17,704 | $-10,971 | -3.55 | 7 / 8 |
| 523356 | 11,871 | $-53,947 | $21,058 | $-75,005 | -4.54 | 5 / 6 |
| 135028 | 198,591 | $-570,021 | $114,470 | $-684,491 | -2.87 | 9 / 12 |
| 168565 | 6,357 | $-11,579 | $259 | $-11,838 | -1.82 | 9 / 12 |

#### Sustained gain with no losing month (12 of the 70, by $/MWh)

| Participant | Cleared MWh | Net P&L | Supply leg | Demand leg | $/MWh | Gaining months / active |
|---|---:|---:|---:|---:|---:|---:|
| 960837 | 347,541 | $1,145,729 | $1,063,141 | $82,587 | 3.30 | 12 / 12 |
| 304312 | 1,252,770 | $3,289,647 | $3,252,688 | $36,959 | 2.63 | 12 / 12 |
| 190657 | 684,447 | $1,418,720 | $1,344,251 | $74,469 | 2.07 | 12 / 12 |
| 369679 | 1,058,845 | $1,981,188 | $1,819,394 | $161,793 | 1.87 | 12 / 12 |
| 182098 | 2,030,512 | $3,544,877 | $3,623,561 | $-78,684 | 1.75 | 12 / 12 |
| 338404 | 884,479 | $1,535,872 | $1,519,803 | $16,069 | 1.74 | 12 / 12 |
| 707669 | 238,586 | $321,155 | $432,942 | $-111,786 | 1.35 | 9 / 9 |
| 365711 | 1,205,014 | $1,217,495 | $1,453,291 | $-235,796 | 1.01 | 12 / 12 |
| 960606 | 1,660,333 | $1,320,897 | $1,213,526 | $107,372 | 0.80 | 12 / 12 |
| 164927 | 930,591 | $649,217 | $845,320 | $-196,103 | 0.70 | 12 / 12 |
| 158679 | 4,347,140 | $2,991,698 | $2,414,751 | $576,947 | 0.69 | 12 / 12 |
| 521860 | 2,010,900 | $747,557 | $1,752,304 | $-1,004,747 | 0.37 | 12 / 12 |

#### Largest sustained losses at one location (top 15 of 94, by persistence then size)

| Participant | Location | Cleared MWh | Net P&L | of which congestion | $/MWh | Losing months / active | Participant overall |
|---|---|---:|---:|---:|---:|---:|---|
| 565964 | 161862 | 125,475 | $-272,529 | $-120,688 | -2.17 | 12 / 12 | $920,126 (sustained gain) |
| 118069 | DLAP_SCE-APND (715108) | 102,602 | $-250,541 | $-24,965 | -2.44 | 12 / 12 | $718,979 (sustained gain) |
| 329633 | 287977 | 95,895 | $-244,535 | $-8,203 | -2.55 | 12 / 12 | $861,753 (sustained gain) |
| 329633 | 126112 | 91,940 | $-236,627 | $-8,024 | -2.57 | 8 / 8 | $861,753 (sustained gain) |
| 565964 | TH_NP15_GEN_OFFPEAK-APND (186976) | 94,660 | $-209,398 | $-122,484 | -2.21 | 12 / 12 | $920,126 (sustained gain) |
| 188821 | DLAP_SCE-APND (715108) | 48,727 | $-155,925 | $-29,910 | -3.20 | 8 / 8 | $901,578 (sustained gain) |
| 190212 | TH_SP15_GEN_ONPEAK-APND (575611) | 74,392 | $-113,887 | $10,263 | -1.53 | 8 / 8 | $473,445 (no tail) |
| 329633 | 131729 | 56,232 | $-102,404 | $-2,957 | -1.82 | 9 / 9 | $861,753 (sustained gain) |
| 329633 | 723326 | 48,823 | $-82,656 | $-7,343 | -1.69 | 8 / 8 | $861,753 (sustained gain) |
| 469913 | 731598 | 29,861 | $-62,818 | $-7,281 | -2.10 | 12 / 12 | $712,621 (sustained gain) |
| 203095 | 159780 | 17,450 | $-44,263 | $-34,567 | -2.54 | 11 / 11 | $2,669,602 (sustained gain) |
| 118069 | 442419 | 23,108 | $-35,940 | $-6,952 | -1.56 | 6 / 6 | $718,979 (sustained gain) |
| 638997 | DLAP_SCE-APND (715108) | 10,096 | $-28,443 | $-1,954 | -2.82 | 7 / 7 | $105,895 (sustained gain) |
| 128095 | DLAP_SCE-APND (715108) | 17,779 | $-27,251 | $7,867 | -1.53 | 6 / 6 | $60,629 (no tail) |
| 739343 | 287977 | 11,526 | $-23,350 | $-2,386 | -2.03 | 12 / 12 | $1,437,233 (sustained gain) |

