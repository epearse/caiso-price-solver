# BP2-02 follow-up: are V172906's 21 high-skill locations real? (caisopeia #1936)

Part 1 of caisopeia #1936. BP2-02 (`docs/bp2_v172906.md`) found 21 of 1,463 locations where V172906's centre
call is right well above its pooled 52.8 %, on a day-clustered z against the pooled rate. This note tests whether that
holds up.

**Result: no single location survives. As a set, the 21 carry a small edge that persists out of sample.** The verdict is
**unresolved, not cleared.**

- Code: `src/analysis/bp2_02_followup.py`. Tests: `tests/test_bp2_02_followup.py`.
- Outputs (gitignored), in `data/derived/bp2/followup/`: `summary.json`, `location_tests_{2024,2025}.parquet`, `focus_21.parquet`.
- Run: `.venv/bin/python src/analysis/bp2_02_followup.py --draws 2000`. It takes about 85 s and peaks at about 7 GB.

## What was tested

The definitions are BP2-02's, unchanged. The **call** is the sign of centre − DA, and the **outcome** is the sign of RT − DA. A
**hit** is a call that matches the outcome. Ties are left out. The statistic is the mean over Pacific days of each day's hit rate.
Recomputed here, it matches BP2-02's own number to 2 × 10⁻¹⁶ at every location in both years.

BP2-02's z has two weaknesses:

1. **Persistence across days.** Congestion regimes last weeks, so a day-clustered standard error is too small.
2. **The wrong baseline.** The pooled rate does not fit a single location. Suppose a location's calls lean one way while real
   time sits on that side of DA for months. That location beats the pooled rate with no skill.

**Week-block placebo (2,000 draws).** Within each location, whole Pacific weeks (starting Monday) of the outcome are permuted
against the calls. Each call keeps its day of week and its hour since local midnight.

- What survives: persistence within each week, in both series.
- What does not survive: any true alignment between calls and outcomes.
- Every location uses the same permutations, so the dependence between nearby nodes survives too.

Two scores come out of each location's placebo distribution (mean `pl_mean`, sd `pl_sd`):

| score | formula | what it asks |
|---|---|---|
| `z_pl` | (obs − pl_mean) / pl_sd | Is there any alignment at all? A call and its outcome share the DA price, so even a fixed centre gains when DA reverts. `z_pl` counts that too. |
| `z_rel` | (obs − pl_mean − typical) / pl_sd | Is this location better than V172906's typical location? `typical` is the day-weighted mean of obs − pl_mean over all tested locations: +0.021 in 2025. |

**The family-wise line** is the 95th percentile, across draws, of the largest standardised placebo statistic over all tested
locations. This max-statistic test allows for the 1,463 tests and for their dependence. It comes to **3.76** in 2025 and
**3.75** in 2024. BP2-02's Bonferroni line is 4.14.

## Result 1: the 2025 outliers are what persistence produces

- **The placebo puts more locations over BP2-02's line than BP2-02 found.** Under the placebo, BP2-02's own z puts a mean of
  **35** locations above its line: median 32, 95th percentile 64. BP2-02 observed **21**, which is fewer than the null
  produces.
- **No location's `z_rel` clears the family-wise line**, in either direction.
- **One location shows alignment beyond persistence.** WILLITS_6_N001 has `z_pl` 3.93. But its `z_rel` is 3.29, under the
  line, and the regime control removes it (R1 `z_rel` 0.10, below). In 2024 its `z_rel` is 0.33.
- **The placebo mean at these locations is high.** Over the 21 it averages 0.606: a fixed call is right about 60 % of the time
  there. BP2-02's comparison against the pooled 52.8 % credited that base rate as skill.

| node (2025 pnode) | link | hit | BP2 z | placebo mean | z_pl | z_rel | R1 z_rel | 2024 hit | 2024 placebo | 2024 z_rel |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| C643TM1_7_N001 (539109) | MW corr. | 0.707 | 10.22 | 0.639 | 2.79 | 2.18 | 3.44 | — | — | — |
| AGUCALG1_7_B1 (494824) | MW corr. | 0.693 | 9.23 | 0.632 | 2.32 | 1.76 | 2.84 | 0.663 | 0.597 | **2.18** |
| INYOKERN_1_N008 (126739) | MW corr. | 0.647 | 7.15 | 0.591 | 2.22 | 1.63 | 0.10 | 0.491 | 0.467 | 0.25 |
| C493GEN_7_N003 (186230) | MW corr. | 0.639 | 6.07 | 0.593 | 1.82 | 1.23 | 2.59 | 0.625 | 0.571 | 1.12 |
| INYOKERN_1_N001 (101106) | MW corr. | 0.629 | 5.69 | 0.611 | 0.70 | 0.12 | −0.89 | 0.543 | 0.474 | 1.43 |
| RANDSBRG_1_N001 (729034) | signature | 0.632 | 5.41 | 0.612 | 0.56 | 0.16 | −0.19 | 0.554 | 0.487 | 0.88 |
| WILLITS_6_N001 (200434) | signature | 0.603 | 4.90 | 0.513 | **3.93** | 3.29 | 0.10 | 0.570 | 0.545 | 0.33 |
| ARCATA_6_N001 (180898) | signature | 0.609 | 4.88 | 0.603 | 0.35 | −0.42 | 0.61 | 0.608 | 0.547 | 1.42 |
| TH_SP15_GEN_ONPEAK-APND (575611) | MW corr. | 0.691 | 4.80 | 0.636 | 0.51 | 0.37 | 1.73 | 0.657 | 0.564 | 0.38 |
| CLERLKE_6_N001 (823591) | signature | 0.630 | 4.79 | 0.515 | 2.35 | 2.04 | −0.07 | 0.556 | 0.541 | −0.01 |
| ARCATA_6_LN001 (265155) | signature | 0.605 | 4.73 | 0.605 | 0.00 | −0.84 | 0.13 | 0.590 | 0.546 | 1.01 |
| HARRIS_6_N003 (173535) | signature | 0.611 | 4.68 | 0.613 | −0.07 | −0.71 | −0.03 | 0.577 | 0.544 | 0.49 |
| HARRIS_6_N001 (847276) | signature | 0.621 | 4.58 | 0.613 | 0.23 | −0.17 | 0.19 | 0.575 | 0.533 | 0.46 |
| GILLRAN_1_LN001 (244237) | signature | 0.596 | 4.41 | 0.537 | 2.85 | 2.15 | 0.87 | 0.528 | 0.483 | 1.57 |
| SOUTHBAS_1_N001 (153374) | MW corr. | 0.672 | 4.41 | 0.680 | −0.06 | −0.17 | 0.38 | 0.526 | 0.489 | 0.10 |
| COTWDPGE_1_N001 (130784) | signature | 0.684 | 4.37 | 0.650 | 0.23 | 0.13 | 0.40 | 0.588 | 0.557 | 0.15 |
| LOGANCR_2_N001 (179084) | signature | 0.661 | 4.29 | 0.644 | 0.19 | 0.02 | 0.02 | 0.536 | 0.515 | 0.08 |
| WHEELBR1_7_B1 (114415) | MW corr. | 0.661 | 4.27 | 0.647 | 0.16 | −0.01 | −0.08 | 0.546 | 0.534 | −0.04 |
| Q643WC2_7_N003 (704612) | signature | 0.627 | 4.24 | 0.579 | 1.12 | 0.78 | 1.68 | 0.563 | 0.507 | 1.34 |
| GROUSCRK_6_N002 (199086) | signature | 0.613 | 4.17 | 0.606 | 0.18 | −0.19 | 0.84 | 0.547 | 0.521 | 0.16 |
| PANRAMA_1_N001 (518647) | signature | 0.663 | 4.15 | 0.646 | 0.17 | 0.02 | −0.23 | 0.579 | 0.546 | 0.23 |

`hit` is the day-mean hit rate. "MW corr." is the Tier 4 MW-correlation link from caisopeia #1877, and "signature" is the
support-signature link.

## Result 2: in 2024, none replicates alone, but the set leans the same way

The 21 are fixed by real node from 2025. At those nodes, the 2024 pseudo-node ids are the 2025 ones. C643TM1_7_N001 has no named
2024 location-hours, which leaves 20.

**2024 as a whole:**

- 918,046 location-hours.
- Pooled hit rate 52.2 %.
- 4 locations above BP2-02's line, against 39 expected under the placebo.
- No location clears the family-wise line.

**The 20, one at a time.** No location clears the one-sided Bonferroni line over 21 tests (z > 2.82). The best is
AGUCALG1_7_B1 at 2.18.

**The 20, as a set.** This is a single test of a set fixed in advance. The set's mean `z_rel` is compared, draw by draw, with
the placebo distribution of the same set's mean, which keeps the dependence between nearby nodes. The independent-node sd would
be 0.22, while the measured null sd is 0.33.

| | locations | mean z_rel | null 95th pct | p (one-sided) | z_rel > 0 |
|---|---:|---:|---:|---:|---:|
| 2025, in sample | 21 | 0.64 | 0.53 | 0.023 | 14 |
| **2024, out of sample** | 20 | **0.68** | 0.52 | **0.018** | **18** |

**The placebo is calibrated: a negative control.** Shifting the outcome calendar by whole weeks (±14 to ±119 days, 32 shifts
per year) breaks any true alignment and keeps every series' persistence and seasonality. Code: `src/analysis/bp2_02_shift_control.py`.

| shifted calendars | set test rejects at p < 0.05 | any location over the family-wise line | mean set z_rel (sd) |
|---|---:|---:|---:|
| 2025 | 1 of 32 | 0 | −0.08 (0.23) |
| 2024 | 0 of 32 | 0 | 0.06 (0.14) |

At the null rate of 5 %, about 3 rejections are expected across both years; 1 was observed. Shifts of 2 to 17 days, which carry
more persistence, gave 0 of 64. A peer study (#1934) found that per-pair and day-clustered nulls over-reject on shifted
calendars. The week-block placebo here does not.

**The edge is broad and does not come from one node.** Drop the three largest and the 2024 mean is still 0.49.

**The edge is smaller than BP2-02 implied.** Over the 20 in 2024:

- Mean hit rate: **57.1 %**, against a placebo mean of 52.8 %.
- That is 4.3 points above their own placebo means, where V172906's typical location in 2024 is 1.5 points above its own.
- So the set sits about **2.8 points** above the typical location (the mean of z_rel × pl_sd).
- BP2-02's 2025 table showed rates of 59 to 68 % against 52.8 %.

## Result 3: regime control

The expected hit rate is recomputed within strata of each location's own hours. A location is then credited only for calls
that beat what the regime's own marginals would get right:

| stratum | what it groups by |
|---|---|
| R0 | the location alone |
| R1 | the location × its DA MCC band (< −5, −5 to −0.5, ±0.5, 0.5 to 5, > 5 $/MWh) |
| R2 | R1 × the hour's top binding DA constraint |

Within stratum s, the expected hit rate is p_s = (n_call+ n_out+ + n_call− n_out−) / n_s². Each hour's excess is hit − p_s,
which is averaged by day and then day-clustered.

**V172906's typical excess shrinks as regimes are added.** Day-weighted over the tested locations:

| | R0 | R1 | R2 |
|---|---:|---:|---:|
| 2025 | 0.021 | 0.009 | 0.002 |
| 2024 | 0.020 | 0.016 | 0.002 |

**Over the 21 in 2025,** the mean excess goes 0.061 (R0), then 0.023 (R1), then 0.014 (R2). The congestion state explains most
of the apparent edge.

**What is left is still above typical.** Mean `z_rel` over the set:

- R1: 0.69 in 2025, 0.48 in 2024.
- R2: 0.69 in 2025, 0.77 in 2024.

These regime z-scores use the day-clustered standard error, not the placebo's, so they are optimistic. Read them only
relative to each other and between R0, R1 and R2.

**One case in point: Inyokern.** INYOKERN_1_N008 has BP2 z 7.15, and R1 takes it to a `z_rel` of 0.10.
`7690-CONTRL-INYOKN_EXP_NG` is the fourth most frequent top binding DA constraint of 2025. Inyokern is the persistent-regime
case the issue warned about.

**What R2 does not capture.** Shift factors are not public, so R2 names the system's top constraint, not the one a node sits
behind. R1 is the location-specific control.

## What this means for Part 2

The issue runs Part 2 (the engine's resources, owners and SCs at these nodes, and the timing of unit events) **only for
locations that survive Part 1. None does.** The recorded outcome is a per-location null. That is unresolved, not cleared,
because the test has limited power:

- At these nodes the placebo sd is 0.02 to 0.15 in 2025 and 0.02 to 0.23 in 2024.
- A real per-location edge of 2 to 5 points is therefore below the family-wise line at most of them.

The set-level result is the one lead: the 21 together sit about 2.8 points above V172906's typical location, out of sample, at
p = 0.018, and the edge partly survives the regime control. Whether Part 2 should run on the set as a whole is filed
separately (see caisopeia #1936's close synopsis). Part 2 also needs a 2025 engine run, and the #1883 runs live on TIDE
(caisopeia #1921).

**2026: no 2026 convergence bids are on disk** (checked 2026-12-10 in `data/derived` here and in caisopeia `data/processed`).
