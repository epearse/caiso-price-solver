# Do the balanced books' losing pairs pay for themselves in uplift avoided? (caisopeia #1984)

CAISO day-ahead market, calendar 2025. This follows up BP1-02 and BP1-04
(`docs/bp1_02_04_pair_pnl_and_charges.md`) and BP1-03 (caisopeia `docs/bp1_03_crr_pairs.md`).

> **Identification policy (BP-07).** Only trading hubs (`TH_…`) and load aggregation points
> (`DLAP_…`) are named. Every other location is a masked number. Participant codes are the
> public feed's pseudonyms. Every statement below is a **screen, not a finding**. A pair
> that pays for itself is explained as to mechanism, not as to intent. A pair that does not
> pay is `unresolved`, not `cleared`.

## Answer

**No losing pair pays for itself in uplift avoided. This is an identity, not an estimate.**
A pair takes the same MWh off supply and off demand. Removing it leaves the book's net
position S − D unchanged in every hour, so the RUC obligation is unchanged too. The run
measures the largest change across all 27 pairs and every hour at 1.4 × 10⁻¹⁴ MWh of
obligation. That holds under any pairing convention, `mwh_min` included, and at either rate.
So for every losing pair, **the loss is larger than the charge it cancels, which is $0.**
622161's SP15 → NP15 on-peak hub pair loses $70,011. Dropping it raises the book's profit
by that amount and costs no uplift.

The charge can only attach to **one leg** of a pair. The demand leg is the one that nets
away supply. Without it, the pair's supply leg sits un-netted and owes a share of the pot.
Measured leg by leg:
- **622161's SP15 → NP15 on-peak pair:** the demand leg (buy NP15) loses $174,162. The
  charge it cancels is $82,276 at BP-08's flat $1.92/MWh, rising to $119,564 at $2.39 with
  the pot allowed to rise.
  - The loss is larger under every reading, so the demand leg does not pay for itself
    either.
  - The book would be net long without that leg in all 786 hours it holds the pair. It is
    net long in none of them as held.
- **Across the 27 pairs:** 6 demand legs gain, so nothing needs explaining. 19 lose more
  than they cancel under every reading. 2 cancel more than they lose under every reading
  at the proportional volume, both in 188821's book, and only one of those two survives
  `mwh_min`. 2 more cross over only at $2.39 (146219, 239638). Details below.

**What is left.** Charge avoidance is not the payer of 622161's losing hub pairs. CRRs were
ruled out at path level by BP1-03. The pairs stay `unresolved`. The hypotheses still open
are outside what public settlement data shows:
- a hedge against a physical or bilateral position (not in the convergence-bid feed);
- a view that lost in 2025;
- a payer at a grain finer than the path (BP1-03 tested paths, not individual CRR nodes).

## Method

`.venv/bin/python src/analysis/bp1984_losing_pair_charge.py`. Measured: 97 s, 7.2 GB peak
footprint. It reuses BP1-02's pair table and rebuilds only the six books in scope. Outputs
go to `data/derived/bp1/` (gitignored):
- `bp1984_losing_pairs_2025.parquet`: one row per pair, every column below;
- `bp1984_summary_2025.json`: reconciliations, rates, per-book charges, input shas.

The rule was fixed in the module docstring before the run. In brief:

1. **Population.** Two sets:
   - BP1-02's table of 5: major pairs with ≥ 3 priced months and ≥ 5 % of the book, that
     lose in most months;
   - every major, rankable pair that loses in most months in the two named books: 7 in
     622161 and 16 in 188821.

   That makes 27 pairs, 22 of which lose for the year. Five lose in most months but gain
   for the year, and are kept as the flag defines them.
2. **Pairs, hour by hour.** BP1-02's rule on BP-03's location-price clearing:
   - same-location supply and demand cancel first;
   - the matched volume min(S, B) of net legs is shared in proportion (BP-09).

   `v_min` = min(sell leg, buy leg), BP-09's `mwh_min`, is the allocation-free upper bound.
3. **The charge.** BP-08's rule (tariff §11.8.6.5.3.1): obligation = x · N / P, where:
   - x = max(0, S − D) is the book's net supply;
   - P = Σ over SCs of max(0, S − D);
   - N = max(0, system Σ(S − D)).

   Everyone else's P and net come from BP-08's own system-price positions, rebuilt with
   its SQL. The target book enters at its location-price position, the basis its pairs are
   priced on.
4. **Counterfactuals, one pair at a time, every other book fixed:**
   - pair removed (S − v, D − v);
   - demand leg removed (D − v);
   - supply leg removed (S − v).

   Each leg removal is run twice:
   - **pot fixed**, N held: BP-08's headline reading;
   - **leg-removed**, N moves with the book: BP-08's sensitivity.

   Dollars use the flat rate **$1.92** and the published-net calibration **$2.39** (BP-08).
5. **Statement.** "Charge cancelled exceeds loss" when the obligation with the leg (or
   pair) removed, minus the actual obligation, times the rate, is larger than the loss.

### Reconciliation

| check | result |
|---|---|
| system P and N vs BP-08's hourly table, 8,733 hours | max \|diff\| 3.2 × 10⁻¹² MWh |
| pair MWh vs BP1-02, 27 pairs | max \|diff\| 1.5 × 10⁻¹¹ MWh |
| pair P&L vs BP1-02 | max \|diff\| $4.4 × 10⁻¹¹ |
| obligation with a pair removed vs actual | max \|diff\| 1.4 × 10⁻¹⁴ MWh |
| 622161 charge, location basis vs BP-08 | $0 vs $0; net long in 0 of 4,050 hours on either basis |
| 188821 charge, location basis vs BP-08 | $1,949 vs $978 |

The two bases differ where a book is near flat: 188821 is net long in 665 location-basis
hours. The demand-leg figures below use the location basis throughout, so a pair and its
book are read on one clearing.

## Results, per pair

Columns:
- **pair P&L**: BP1-02's annual pair P&L, which this run reproduces.
- **demand leg**: the P&L of the buy leg, energy component included.
- **cancels**: the charge the demand leg cancels, as four figures:
  - at $1.92 with the pot fixed;
  - at $2.39 with the pot fixed;
  - at $1.92 with the pot rising (leg-removed);
  - at $2.39 with the pot rising.
- **net long without demand leg**: hours the book would be net long without the leg,
  out of the hours it holds the pair.

The pair itself cancels $0 in every row.

| book | sell at | buy at | share | months losing / priced | pair P&L | demand leg | cancels: $1.92, $2.39 pot fixed; $1.92, $2.39 pot rising | net long without demand leg |
|---|---|---|---:|---:|---:|---:|---|---:|
| 101449 | 781633 | NP15 on-peak | 15.7 % | 2 / 3 | +$570 | −$5,822 | $269 · $335 · $270 · $336 | 88 / 88 |
| 146219 | 160847 | 106030 | 96.3 % | 3 / 3 | −$128 | −$3,637 | $2,916 · $3,636 · $2,930 · **$3,653** | 272 / 272 |
| 161150 | NP15 on-peak | SP15 on-peak | 5.7 % | 6 / 8 | −$21,013 | −$58,871 | $13,187 · $16,443 · $13,449 · $16,769 | 422 / 422 |
| 239638 | SP15 off-peak | NP15 off-peak | 17.6 % | 3 / 3 | −$5,118 | −$767 | $686 · **$855** · $699 · **$871** | 115 / 115 |
| 622161 | SP15 off-peak | NP15 off-peak | 2.2 % | 5 / 6 | −$125,904 | −$50,487 | $32,819 · $40,921 · $39,445 · $49,183 | 183 / 183 |
| 622161 | **SP15 on-peak** | **NP15 on-peak** | 7.4 % | 5 / 7 | **−$70,011** | **−$174,162** | $82,276 · $102,586 · $95,892 · $119,564 | 786 / 786 |
| 622161 | ZP26 on-peak | NP15 on-peak | 1.6 % | 5 / 7 | −$41,156 | −$98,831 | $19,430 · $24,226 · $20,740 · $25,860 | 441 / 444 |
| 622161 | SCE load point | NP15 on-peak | 2.1 % | 3 / 4 | −$26,351 | −$85,277 | $22,405 · $27,935 · $23,745 · $29,607 | 617 / 619 |
| 622161 | PG&E load point | ZP26 on-peak | 1.4 % | 3 / 5 | −$25,034 | +$32,784 | $11,833 · $14,754 · $13,742 · $17,134 | 341 / 341 |
| 622161 | SP15 on-peak | ZP26 on-peak | 1.8 % | 3 / 4 | −$9,374 | +$12,477 | $17,825 · $22,225 · $19,588 · $24,423 | 428 / 428 |
| 622161 | ZP26 on-peak | SP15 on-peak | 2.1 % | 3 / 5 | +$44,916 | −$59,493 | $31,714 · $39,544 · $33,844 · $42,199 | 504 / 507 |
| 188821 | 974022 | NP15 on-peak | 0.5 % | 3 / 4 | −$12,333 | +$9,041 | $2,835 · $3,535 · $2,877 · $3,588 | 767 / 773 |
| 188821 | 140039 | NP15 on-peak | 0.2 % | 3 / 4 | −$6,542 | +$7,836 | $1,070 · $1,335 · $1,078 · $1,344 | 732 / 740 |
| 188821 | **PG&E load point** | **SP15 on-peak** | 1.4 % | 5 / 9 | −$5,843 | −$5,194 | **$13,502 · $16,835 · $13,802 · $17,210** | 1,736 / 1,750 |
| 188821 | PG&E load point | VEA load point | 0.2 % | 4 / 5 | −$4,183 | −$4,556 | $2,675 · $3,335 · $2,701 · $3,368 | 688 / 700 |
| 188821 | PG&E load point | 524045 | 0.3 % | 4 / 6 | −$3,866 | −$4,720 | $3,367 · $4,198 · $3,407 · $4,248 | 832 / 844 |
| 188821 | 602445 | 840895 | 0.5 % | 5 / 9 | −$3,614 | −$19,154 | $6,804 · $8,484 · $6,845 · $8,535 | 2,991 / 3,083 |
| 188821 | 304808 | SCE load point | 0.2 % | 5 / 6 | −$3,221 | −$11,149 | $5,372 · $6,698 · $5,396 · $6,728 | 1,479 / 1,507 |
| 188821 | 229047 | NP15 on-peak | 0.4 % | 5 / 8 | −$2,137 | +$4,116 | $2,811 · $3,505 · $2,834 · $3,534 | 1,225 / 1,256 |
| 188821 | 210353 | NP15 on-peak | 0.2 % | 3 / 4 | −$1,769 | +$1,650 | $1,487 · $1,854 · $1,499 · $1,870 | 604 / 611 |
| 188821 | PG&E load point | 121395 | 0.2 % | 2 / 3 | −$1,666 | −$5,995 | $1,830 · $2,281 · $1,844 · $2,299 | 722 / 730 |
| 188821 | 570675 | 840895 | 0.2 % | 5 / 7 | −$1,369 | −$7,031 | $1,882 · $2,347 · $1,889 · $2,356 | 1,704 / 1,743 |
| 188821 | **570675** | **NP15 off-peak** | 0.2 % | 4 / 7 | −$723 | −$2,006 | **$2,021 · $2,520 · $2,062 · $2,572** | 272 / 272 |
| 188821 | 974022 | SCE load point | 0.2 % | 5 / 8 | −$76 | −$13,195 | $6,685 · $8,335 · $6,706 · $8,361 | 1,634 / 1,705 |
| 188821 | 208692 | NP15 on-peak | 0.2 % | 4 / 6 | +$1,689 | −$3,924 | $2,784 · $3,471 · $2,798 · $3,489 | 1,085 / 1,108 |
| 188821 | 129490 | 840895 | 0.2 % | 5 / 9 | +$2,528 | −$9,002 | $4,028 · $5,022 · $4,035 · $5,032 | 3,423 / 3,807 |
| 188821 | 304808 | 840895 | 0.5 % | 4 / 7 | +$3,215 | −$18,903 | $8,787 · $10,956 · $8,846 · $11,029 | 3,004 / 3,094 |

Hub names are shortened (`NP15 on-peak` = `TH_NP15_GEN_ONPEAK`); load points are the
`DLAP_PGAE`, `DLAP_SCE` and `DLAP_VEA` aggregation points. **Bold** dollar figures mark the
readings where the charge cancelled exceeds the demand leg's loss.

### Both tails

**Pairs, whole.** In all 22 pairs that lose for the year, the loss is larger than the
charge cancelled, which is $0. None is explained by uplift avoidance.

**Demand legs that pay for themselves:**
- **Under every reading at the proportional volume (2), both in 188821's book:**
  - PG&E load point → SP15 on-peak: the leg loses $5,194 and cancels $13,502–$17,210.
  - 570675 → NP15 off-peak: the leg loses $2,006 and cancels $2,021–$2,572. The margin is
    $15 at the flat rate.
- **At $2.39 only (2):**
  - 239638's SP15 → NP15 off-peak pair: the leg loses $767 and cancels $855–$871.
  - 146219's pair: the leg loses $3,637 and cancels $3,653, at $2.39 with the pot rising
    only. The margin is $16.

  These four are explained, at the leg level, as the hedge of a supply leg's charge.
  Holding the pair beats holding the supply leg alone. It does not make the pair beat
  holding neither leg.

**Demand legs whose loss is larger, and so still unexplained (19 under every reading):**
- all four losing demand legs in 622161's book, including the SP15 → NP15 on-peak leg, by
  $55 k–$92 k;
- 161150's NP15 → SP15 on-peak leg, by $42 k–$46 k;
- 13 more in 188821's book, and 101449's.

**By book**, summing every pair in scope:

| book | demand legs' P&L | charge they cancel ($1.92 pot fixed … $2.39 pot rising) |
|---|---:|---|
| 622161 | −$422,990 | $218,301 … $307,971 |
| 188821 | −$82,186 | $67,940 … $85,559 |
| 161150 | −$58,871 | $13,187 … $16,769 |
| 101449 | −$5,822 | $269 … $336 |
| 146219 | −$3,637 | $2,916 … $3,653 |
| 239638 | −$767 | $686 … $871 |

## Hour level (Do, item 2)

**Without the pair:** the book is net long in exactly the hours it already is: 0 of
622161's 3,308 pair-hours, and the same count as actual for every pair. That is the
identity again.

**Without the demand leg:**
- the book would be net long in **90 % to 100 %** of the hours it holds the pair (median
  99.2 %);
- for 622161, in 3,300 of 3,308 pair-hours (99.8 %), and in all 786 for the
  SP15 → NP15 on-peak pair.

Each demand leg does net away its supply leg. What it cancels is smaller than what it
loses, except in the four rows above.

## How much `mwh_min` moves it (BP-09)

- **Pair level:** it does not move. The identity holds for any v.
- **Demand-leg level:** `v_min` is 1.0 to 10.4 times the proportional volume. Both the
  leg's P&L and the charge it cancels scale with it.
- **The count of demand legs whose cancelled charge exceeds the loss:**
  - 2 at $1.92 under both volumes, but not the same two;
  - at $2.39 with the pot rising, 4 under the proportional volume and 5 under `v_min`.
- **The change at `v_min`:**
  - adds 188821's PG&E load point → 524045 at every reading;
  - adds 622161's SP15 → NP15 off-peak pair at $2.39 with the pot rising only (the leg
    loses $49,396 and cancels $50,292);
  - drops 188821's 570675 → NP15 off-peak, the $15-margin row: under `v_min` its leg loses
    $11,764 and cancels $4,589–$5,932.

  So only one demand leg pays for itself under both conventions and every reading: 188821's
  PG&E load point → SP15 on-peak.
- **622161's SP15 → NP15 on-peak leg** stays "loss exceeds" under `v_min`: it loses
  $152,935 and cancels $86,597–$127,104.

## Limits

1. **Pairs are a convention (BP-09).** The pair-level identity does not depend on it. The
   demand-leg figures do, and `mwh_min` bounds them.
2. **The rate is flat.** The hourly uplift rate is not published (BP-08). A book trading
   in high-uplift hours is mispriced by an amount whose sign public data cannot show. The
   $1.92 and $2.39 readings bracket only the level.
3. **A demand leg's P&L includes the energy spread.** That spread cancels inside a pair
   but not inside a leg. "Demand leg pays for itself" compares holding the pair with
   holding the supply leg alone. That trade carries energy price risk the pair does not.
4. **Annual sums.** Months are not tested separately here; BP1-02's month counts are
   quoted.
5. **Positions are reconstructions.** Each book is on BP-03's location-price clearing and
   everyone else on BP-08's system-price clearing. For near-flat books the two disagree on
   whether an hour is net long. It is the reason 188821's actual charge is $1,949 here and
   $978 in BP-08.
6. **Other charges are not modelled.** The IFM virtual-demand tier was $0 in 2025 (DMM
   Table 14.1, via BP-08), so removing a supply leg saves at most the RUC charge. The
   supply-leg column in the parquet is ≤ $0 for every pair.
