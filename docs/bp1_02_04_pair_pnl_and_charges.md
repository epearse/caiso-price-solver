# Balanced books: pair profit and loss, and the charges balance avoids (BP1-02, BP1-04)

CAISO day-ahead market, calendar 2025. Items BP1-02 and BP1-04 of pattern BP1
(offsetting positions), tracked in caisopeia #1879. BP1-03, the CRR join, lives in
caisopeia beside BP-06 (`src/bp1_03_crr_pairs.py`, `docs/bp1_03_crr_pairs.md`) and reads
this item's pair tables.

> **Identification policy (BP-07).** Only trading hubs and load aggregation points are
> named, and only where caisopeia's crosswalk accepts the name (#1877, merged as #1901).
> Every other location is a masked number. Participant codes are the public feed's
> pseudonyms. Every flag below is a **screen, not a finding**, and no book is cleared by
> falling outside one.

**Universe.** The 42 participants whose 2025 offsetting share is above 90 % on cleared MW
at each location's own price (BP1-05). BP1-01's 43 is the same count at the system price;
866816 drops out at location prices.

## BP1-02: profit and loss of each pair, leg by leg

`.venv/bin/python src/analysis/bp1_02_pair_pnl.py`. This takes 11.6 min, with a 9.4 GB
resident and 17.6 GB peak footprint. It writes these outputs to `data/derived/bp1/`
(gitignored):
- `bp1_02_pair_month_2025.parquet` (participant × pair × month)
- `bp1_02_pairs_2025.parquet`
- `bp1_02_participants_2025.parquet`
- `bp1_02_bp04_loss_legs_2025.parquet`
- `bp1_02_summary_2025.json`

### Method (fixed before the run; the module docstring is the record)

- **Pairs are rebuilt hour by hour on BP-03's location-price clearing.** This is the
  clearing BP-04 prices, so pair and participant P&L share one basis. The pair split is
  BP-09's convention:
  - supply and demand at one location cancel first, as a self pair with zero P&L;
  - the matched volume min(Σ net sell, Σ net buy) is then shared out in proportion to
    each leg.

  BP1-01's book used the system-price clearing, so a pair's volume differs a little from
  BP1-01's.
- **Leg P&L** follows the tariff §11.3 sign, as in BP-04:
  - supply leg = v × (DA − RT) at the sell location;
  - demand leg = −v × (DA − RT) at the buy location.
- **A pair's P&L is congestion and losses only.** The energy price is the same at every
  location in an hour, so it cancels inside a pair.
- **A pair is major** when it is in its participant's core (the pairs that reach 50 % of
  matched volume) or holds at least 1 % of it.
- **Flags.** A pair is flagged when it loses, or gains, in more than half of its priced
  months. Ranks need at least 3 priced months.

### Reconciliation

| | |
|---|---:|
| Rebuilt offsetting volume vs BP1-05, worst participant | relative error 1.1e-14 |
| Pairs, all 42 books | 7.30 M |
| Pair MWh priced (both legs named) | 91.5 % |
| Pair P&L, all pairs | +$19.68 M, of which congestion +$19.24 M and loss +$0.44 M |

The pair total sits below BP-04's $21.28 M for the same 42 participants. The difference is
the unmatched, one-sided part of each book, plus the 8.5 % of pair MWh that has an
unpriced leg.

### Results

**The major-pair rule, as fixed, takes 107,240 pairs, and almost all of them belong to
ladders.** A ladder's core runs to tens of thousands of small pairs: 754877 alone has
65,276. Read the ranking by book shape (BP1-01's shapes):

| book shape | rankable major pairs | their MWh | lose most months | gain most months | P&L |
|---|---:|---:|---:|---:|---:|
| concentrated | 73 | 8.46 M | 19 | 50 | +$6.13 M |
| middle | 341 | 2.92 M | 56 | 248 | +$2.45 M |
| ladder | 94,119 | 3.84 M | 26,407 | 56,058 | +$4.93 M |

**Large pairs rarely lose persistently.** 39 rankable pairs each hold at least 5 % of a
book. 33 of them gain in most months, and 5 lose:

| participant | sell at | buy at | share of book | months losing / priced | pair P&L | of which congestion |
|---|---|---|---:|---:|---:|---:|
| 239638 | SP15 hub, off-peak | NP15 hub, off-peak | 17.6 % | 3 / 3 | −$5,118 | −$5,182 |
| 146219 | 160847 | 106030 | 96.3 % | 3 / 3 | −$128 | −$157 |
| 161150 | NP15 hub, on-peak | SP15 hub, on-peak | 5.7 % | 6 / 8 | −$21,013 | −$18,694 |
| 622161 | SP15 hub, on-peak | NP15 hub, on-peak | 7.4 % | 5 / 7 | −$70,011 | −$51,148 |
| 101449 | 781633 | NP15 hub, on-peak | 15.7 % | 2 / 3 | +$570 | +$686 |

The fifth row is a flag on months, not on dollars: 101449's pair loses in 2 of 3 months
and is up for the year.

- **622161 is the lead.** It is one of the two books the issue names, and it is more than
  99 % balanced. It holds the SP15 → NP15 on-peak hub pair at 141 MW in the hours it holds
  it, and loses on it in 5 of 7 months, $70 k in all. The rest of its book pays: its main
  pair, the PG&E load point → NP15 on-peak hub, made +$613 k. Its whole book made
  +$388 k (BP-04).
  - That is the shape BP-04 called "a position paid for elsewhere".
  - **BP1-03 tests the CRR route for this pair, and finds no CRR on the benefiting path in
    any month of 2025.**
  - BP1-04 shows that the book avoids $744 k of uplift by staying balanced.
- **The BP4 pair (PG&E load point → NP15 on-peak hub) pays almost every holder.** 29 of
  the 42 books hold it, for 6.64 M MWh. 27 of the 29 gain in most months, for +$5.14 M in
  all ($0.77/MWh), and congestion carries all of it.

**BP-04's lead: is a leg that loses steadily paid for by its pair?** 64 of BP-04's
location-level sustained losses sit inside the 42 balanced books. In **46 of the 64**, the
location loses inside its pairs while those pairs, taken whole, make money: the other leg
pays. Read this with the caveat below. It says the loss is inside a profitable spread, not
why the spread is held.

**The leg-split screen turned out to be uninformative, and is reported as such.** It flags
a pair as `subsidised` when one leg loses for the year while the pair gains. It flags
46,738 of the 94,533 rankable pairs. That is mechanical: the energy price cancels inside a
pair, so in any month with a non-zero energy spread one leg loses that spread to the
other. The rule was fixed before the run and is not swapped afterwards. A re-specification
on congestion legs alone is the natural follow-up, and it would be post hoc.

## BP1-04: is exact balance chosen to avoid charges?

`.venv/bin/python src/analysis/bp1_04_charges.py`. This takes 10 s with a 0.3 GB peak.
Outputs: `bp1_04_participants_2025.parquet`, `bp1_04_days_2025.parquet` and
`bp1_04_summary_2025.json`.

**The charge.** BP-08 (caisopeia #1878, `docs/bp08_bcr_offsetting.md`) models the 2025 RUC
bid-cost uplift on net virtual supply. Netting is per Scheduling Coordinator and hour,
across every location, at a flat $1.92 per MWh of obligation. Its `avoided_usd` is the
charge a participant's own demand leg nets away, one participant at a time.

### Part A: avoided charge against trading profit

The profit is BP-04's annual LMP P&L, before uplift. The statement is
`avoided exceeds profit` when BP-08's avoided charge is larger.

It is **robust** when two other readings agree:
- the rate calibrated to the published system net ($2.39, scaling avoided by 1.245);
- BP-08's leg-removed sensitivity.

| | participants | avoided exceeds profit | of which robust |
|---|---:|---:|---:|
| above 99 % balanced | 8 | **6** | 6 |
| 90–99 % | 34 | 18 | 18 |
| **all 42** | 42 | **24** | 24 |

Six statements are rate-sensitive, and all six read `profit exceeds avoided` at the flat
rate: 911117, 990504, 146301, 128095, 153443 and 131103.

**The two books the issue names:**

| participant | balance | trading profit (BP-04) | avoided (BP-08) | at $2.39 | leg removed | charge paid |
|---|---:|---:|---:|---:|---:|---:|
| 622161 | 99.9 % | $388,316 | **$744,341** | $927,130 | $1,058,240 | $0 |
| 188821 | 99.9 % | $901,578 | **$1,236,521** | $1,540,176 | $1,693,593 | $978 |

Both avoid more in charges than they earn trading, under every reading. 622161 is never
net long in any hour, so it pays nothing. Across all 42 books, avoided charges are $19.0 M
against $21.3 M of trading profit.

What "avoided exceeds profit" means here: **the book could not carry the uplift it would
owe un-netted.** At its 2025 trading profit, it is viable only as a balanced book. It does
**not** say the balance is chosen for the charge. A balanced book is also the natural
shape of a spread trade (BP-09), and the data cannot separate the two motives.

### Part B: does balance tighten on days when the charge is high?

**Statistic.** For each participant and Pacific day:
- **exposure u** is the share of its supply left un-netted, Σ max(0, S − D) / Σ S, summed
  across every location (the tariff's netting unit);
- **intensity c** is the obligation per MWh of positive net supply set by everyone else
  (N₋ᵢ / P₋ᵢ). Leaving the participant out keeps its own position off both sides.

**Null.** The statistic is Spearman ρ(u, c). The null shuffles c among days within a
calendar month, 2,000 draws, one-sided for ρ < 0.

**Call.** A book is called only with ρ < 0 and p < 0.05 at both seeds (1879 and 7).

| call | participants |
|---|---:|
| tightens when charge is high | **7** (6 survive BH at q = 0.05) |
| no association detected | 33 |
| untestable: never net long, so exposure is constant | 2 (622161, 990504) |

The seven:

| participant | balance | ρ | p (seed 1879 / 7) | prior-day ρ (p) | Part A |
|---|---:|---:|---|---|---|
| 754877 | 99.4 % | −0.154 | 0.000 / 0.003 | +0.051 (0.95) | avoided exceeds profit |
| 118069 | 98.9 % | −0.130 | 0.027 / 0.023 | −0.039 (0.65) | avoided exceeds profit |
| 203536 | 98.6 % | −0.070 | 0.000 / 0.000 | −0.016 (0.006) | avoided exceeds profit |
| 208221 | 98.3 % | −0.182 | 0.015 / 0.019 | −0.228 (0.003) | profit exceeds avoided |
| 559994 | 97.5 % | −0.052 | 0.001 / 0.001 | +0.005 (0.02) | avoided exceeds profit |
| 173506 | 96.8 % | −0.177 | 0.000 / 0.000 | −0.101 (0.001) | profit exceeds avoided |
| 188853 | 96.7 % | −0.138 | 0.000 / 0.000 | −0.138 (0.000) | avoided exceeds profit |

**Reading.**
- **The two named books cannot be tested this way.** 622161 is never net long. 188821 shows
  no association (ρ −0.015, p 0.16).
- **754877 is the largest avoider in the market ($1.84 M), and it is one of the seven.** Its
  balance tightens on high-intensity days. On the prior day's intensity it shows nothing
  (ρ +0.05). Same-day intensity is not known when bids are submitted. So this is
  co-movement with the market's net position, not a response to a known price.
- **Same-day co-movement has a mechanical reading.** On days when the rest of the market is
  long, a participant's own supply leg may clear less, which tightens its balance without
  any decision about the charge. Only the prior-day column is a response to information
  the participant had, and four of the seven show it there too: 203536, 208221, 173506 and
  188853. Even that column does not identify intent.
- **The null is not centred on zero.** Shuffling within months keeps the between-month
  association. So p can fall below 0.05 while ρ is positive. 739343 is the case: ρ +0.029,
  p 0.004 and 0.010. As fixed, the call needs both conditions, so 739343 is not called.

## Limits

1. Pairs are a convention: with several legs a side, which sale goes with which purchase is
   not observable (BP-09). `mwh_min` bounds are in BP-09, not rebuilt here.
2. The supply/demand split is BP-03's reconstruction (97.8 % of named node-hours within
   0.1 MW of published net awards).
3. BP-08's positions use the system-price clearing estimate; BP-04's profit uses location
   prices. The rate is flat: the hourly uplift rate is not published, so Part B measures
   the allocation N/P, not the dollars per MWh, and Part A's level is the annual average.
4. RT is the FMM price (BP-01); settlement detail beyond §11.3 is not modelled.
5. The leg-split screen is uninformative (above); the BP-04 loss-leg cross-tab inherits the
   same energy-cancellation caveat.
