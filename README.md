# CAISO Day-Ahead Price Solver

**Live site → https://arochaja.github.io/caiso-price-solver/**

A surrogate for CAISO's day-ahead energy market: it takes an hour's **anonymised bid
stack** — physical offers plus convergence (virtual) bids — clears it, and produces
prices at every one of ~16.8k grid nodes, shown on a map against what actually
happened.

It exists to answer two questions:

1. **What do virtual bids do to prices?** They move the modelled day-ahead system energy
   price in almost every hour, but **the direction depends on one modelling choice** — how
   the availability derate is applied to virtual bids. As first built the model said they
   raised it by $1.42/MWh; treating virtual supply and demand alike, they lower it by
   $1.6–2.6/MWh. See
   [What virtual bids do to the price](#what-virtual-bids-do-to-the-price).
2. **Which bidders move prices most?** Each anonymised bidder is removed and the market
   re-cleared, hour by hour, giving a signed price impact per bidder.

Both are answered by *re-clearing the market*, not by ablating a regression feature.

What this project does **not** answer is whether virtual bidding lowers the cost of
procurement. It measures a change in the day-ahead system energy price; it has no
real-time prices, no uplift and no congestion costs. See [Limitations](#limitations).

## What virtual bids do to the price

Every hour is cleared twice — full stack, then with all convergence bids removed — holding
the availability derate δ fixed. The result turns on what δ is allowed to scale.

δ stands for physical capacity that is offered but undeliverable (see below). That does not
describe a financial bid. As first built, the engine nevertheless multiplied the *whole*
supply curve by δ ≈ 0.70, virtual supply included, and left the demand curve — virtual
demand included — alone. So 100 MW of virtual supply counted as about 70 MW while 100 MW of
virtual demand counted as 100 MW: a trader with equal buy and sell volume looked like a net
buyer, and removing virtuals mechanically lowered the modelled price. Three treatments are
now implemented:

| Mode | δ scales | δ fitted at the realised price p* as |
|---|---|---|
| `all_supply` (original) | all supply, incl. virtual | `demand / supply` |
| `physical_only` (**default**) | physical supply only | `(demand − virt_supply) / phys_supply` |
| `symmetric` | all supply and virtual demand | `phys_demand / (supply − virt_demand)` |

Over the **full year** (8,734 priced hours of 2025, no hours skipped in any mode):

| Mode | Mean, unweighted | Median | Load-weighted mean | Hours price raised | Annual effect | Net virtual position as modelled |
|---|---:|---:|---:|---:|---:|---:|
| `all_supply` | +$1.42 | +$0.40 | +$1.37 | 55.5% | +$277M | 626 MW net **demand** |
| `physical_only` | −$2.62 | −$2.65 | −$2.64 | 17.7% | −$534M | 1,097 MW net supply |
| `symmetric` | −$1.61 | −$1.71 | −$1.63 | 17.6% | −$328M | 694 MW net supply |

**The sign flips over the full year, not just on a sample.** Under the original treatment
virtual bids appear to raise the day-ahead system energy price; under either treatment
that weights virtual supply and virtual demand equally they lower it, in about 82% of
hours and in every calendar month under `physical_only`. The two even-handed treatments
agree on the sign in 99.8% of hours and differ only in size.

The mechanism is the net position. Undiscounted, virtual bids priced at or beyond the
realised price are a net *supply* of 1,097 MW on average, and net supply in 81.7% of hours.
Derating virtual supply but not virtual demand turns that into 626 MW of net demand.

All three modes reproduce the published price in the with-virtuals case identically
(median miss 3&cent;, 99th percentile 23&cent;, worst 75&cent;). `all_supply` reproduces the
originally published overall figures exactly (mean 1.4183, median 0.40, n 8,734).

How to read this:

- **"Annual effect" is price change × ISO load, summed over the year — the day-ahead
  energy cost effect, system price only. It is not a procurement cost and not a saving to
  load.** It excludes real-time settlement, uplift and congestion; commitment is frozen;
  and load's net exposure to the day-ahead price is far smaller than gross load.
- "Priced at or beyond the realised price" uses the *system* energy price. Real virtual
  bids clear against nodal prices, so this approximates cleared volume.
- `physical_only` is the default because it is the least arbitrary, not because it is
  right. Some virtual bids do fail to clear behind congestion, on both sides, and without
  a network model no single scalar is exact. The direction is robust to treating the two
  virtual sides alike; the magnitude is not, and ranges from −$1.6 to −$2.6/MWh here.
- The 120 exported hours give the same picture with different magnitudes (+$3.14 / −$1.53
  / −$0.91): `python src/analysis/derate_sample.py`.

The load-weighted mean weights each hour by `iso_load`; the unweighted mean counts a
3 a.m. hour the same as a 6 p.m. peak. A full-year run also reports
`delta_price × iso_load` summed over the year. That figure is the **day-ahead energy cost
effect, system price only** — not a procurement cost.

To reproduce the table: `python src/analysis/derate_sample.py` (reads only the bundle).

## Anonymity

CAISO publishes bids under rotating-looking sequence numbers. `RESOURCEBID_SEQ`,
`SCHEDULINGCOORDINATOR_SEQ`, `PSEUDO_NODE_ID` and `PSEUDO_SC_ID` are used as *stable
pseudonyms* — group-by keys and learned model effects. **This project never maps one to a
named plant or a market participant.**

**One exception, and only one: aggregate pricing locations.** A masked location may be
named when it is a trading hub or a load aggregation point (for example `TH_NP15_GEN_ONPEAK`
or `DLAP_PGAE`). These are averages over many nodes, they are the public keys of CAISO's
own cleared-award feed, and dozens of participants trade at each, so the name identifies
nobody. Every other masked location stays masked here: an ordinary node can sit at a
single plant, and a plant's name narrows toward its owner. A hub or load point is named
only on a stated measurement (the method and its match statistic are given beside the
name), never by assertion.

Node coordinates on the map come from CAISO's own published `LMPLocations` file keyed on
**real** `NODE_ID`s taken from the LMP data, which is a separate, public dataset and
involves no de-anonymisation.

### What identification can and cannot reach

- **Locations can resolve.** Masked bid volume at a location can be matched against
  CAISO's published net cleared virtual volume at named locations. This project publishes
  the result for hubs and load points only.
- **Virtual participants cannot be named from public data.** No convergence-bid feed
  carries a participant name at any level of detail, so there is nothing to match against.
- **Generator de-anonymisation does not apply.** That method matches masked bids to
  physical records (emissions monitors, capacity ratings, outage tickets, coordinates). A
  virtual bid has none.
- **The candidate set is closed but not separable.** CAISO publishes the list of
  registered convergence bidding entities. Every participant number is one of those names;
  public data cannot say which.

### Evidence standard

Circumstantial evidence about a participant (a behavioural break that coincides with a
dated registration, credit or rule change, and the like) is recorded as circumstantial:
with its date and source, with the other entities it fits equally well, and never as a
match. No document in this project presents a participant number as a named entity.

Both ID spaces turn out to be stable across all of 2025 (pseudo-node Jan∩Jul =
3,235/3,351; resource Jan∩Jul = 1,633/1,840), which is what makes year-long
pseudonymous effects learnable at all.

## How it works

CAISO publishes `LMP = MCE + MCC + MCL`, and the identity holds exactly in this data
(max residual 4e-5). The decisive structural fact is that **MCE is a single system-wide
number per hour** — identical at all 16,871 nodes. That splits the problem cleanly:

```
        bid stack ──► aggregate supply / demand curves
                              │
                     merit-order intersection
                              │
                      δ · supply(p) = demand(p)
                              │
                          MCE  (one scalar per hour)
                              +
        node stats + system state ──► ML basis model ──► MCC + MCL (per node)
                              =
                          nodal LMP
```

### The availability derate, δ

A raw merit-order clear is far too cheap: on a July peak hour the stack offers 68 GW at
or below the actual $52.28 price while only ~41 GW was really dispatched. The gap is
capacity that is offered but undeliverable — stranded behind transmission constraints,
held for ancillary services, or uncommitted. One scalar per hour carries all of it:

```
δ = demand(p*) / supply(p*)     evaluated at the realised price p*
```

That is the original `all_supply` form, which scales every supply block. Which blocks δ
scales is selectable (`all_supply`, `physical_only`, `symmetric` — see above); each mode
has its own balance condition and its own fitted δ, all defined in one place,
`engine.clearing.fit_delta`. The counterfactuals default to `physical_only`. The
price-forecasting model and the validation tables below use `all_supply`, where δ is only
a calibration scalar and the published numbers were produced.

Measured over 2025 the `all_supply` δ is remarkably stable: **δ = 0.70 ± 0.08** (5–95%: 0.59–0.85). For
prediction it is forecast from observables; for historical counterfactuals it is held at
its implied value, so the unmodified case lands on CAISO's published price to
within bid-price granularity — median 2&cent;, worst 25&cent; over 120 sampled hours — and
every reported difference is attributable to the bids that were removed. It cannot agree
to the cent in general: the engine clears at a *submitted bid price*, while CAISO's energy
price is an LP dual that coincides with one in only ~21% of hours.

## Results

Chronological split — trained on January–September, tested on October–December. A random
split would leak, since adjacent hours are highly correlated.

### System energy price

| Model | MAE $/MWh | RMSE | R² |
|---|---:|---:|---:|
| **Structural (merit-order + derate)** | **2.74** | 3.45 | **0.933** |
| Structural + ML residual | 3.07 | 3.88 | 0.916 |
| Pure ML (no engine) | 3.12 | 3.93 | 0.913 |
| Persistence (yesterday, same hour) | 5.05 | 7.14 | 0.714 |
| Raw engine, uncalibrated | 14.73 | 15.38 | −0.326 |

The structural model wins outright. Imposing the merit-order mechanism and learning only
what the engine cannot see beats letting a gradient-boosted model infer the whole price
relationship from the same inputs — and it is the only variant whose counterfactuals are
causal within the model.

### Nodal prices

| Target | MAE $/MWh | RMSE | R² |
|---|---:|---:|---:|
| Full LMP: structural MCE + ML basis | 3.75 | 7.33 | 0.746 |
| Full LMP: perfect MCE + ML basis *(ceiling)* | 2.04 | 6.51 | 0.799 |
| Full LMP: structural MCE only, no basis | 4.29 | 8.64 | 0.647 |
| Basis alone: LightGBM | 2.04 | 6.51 | 0.326 |
| Basis alone: per-node mean *(baseline)* | 2.57 | 7.02 | 0.222 |

Congestion is genuinely hard: MCC is exactly zero 78% of the time and above $20 in only
1.2% of node-hours. With no network topology in the model, an R² of 0.33 on the basis is
about what the data supports — but it still beats a per-node fixed effect by a wide margin.

## The app

Five tabs, at `http://localhost:5180`:

| Tab | What it does |
|---|---|
| **Solver** | Pick an hour, edit the bid stack (withhold virtuals, withhold a bidder, shift offers, scale volumes), choose the derate treatment, watch the market re-clear. Nodal prices land on a map of California — model, actual, or signed error. |
| **Virtual bids** | The with/without-virtuals counterfactual under all three derate treatments, with unweighted and load-weighted means. |
| **Price setters** | Who is *marginal* — whose block sits exactly at the clearing price — and how that differs from who is pivotal. |
| **Bidder influence** | Leave-one-out price impact per anonymised bidder, at SC and resource level. |
| **Validation** | Held-out accuracy for all five models, plus predicted-vs-actual over the test period. |
| **Model spec** | Architecture, the derate, training data, feature importances and hyperparameters — read live from the trained artefacts rather than restated, so the page cannot drift from what was trained. |

Light and dark themes are both supported (toggle at top right, with a follow-OS option).
The two modes use separately stepped hues rather than one palette reused: the sequential
price ramp in particular runs *dark→light* on the dark basemap and *light→dark* on the
light one, so the highest prices always sit furthest from the background rather than
disappearing into it.

## The static site

The live site is a full build with no server. The merit-order engine is ported to
TypeScript (`web/src/lib/engine.ts`) and runs in the browser, so clearing, bidder
withholding and curve shifts are genuinely interactive rather than replayed — over a
curated **120 hours** (10 per month, including each month's price and load extremes)
rather than all 8,760. Nodal basis is precomputed for the baseline and no-virtuals
cases; other scenario edits move the system price and hold basis fixed. Every
whole-year analysis is exact.

The port is **verified against the Python engine on every exported hour**, not assumed
equivalent. That check caught three defects that would otherwise have shipped as a
silent browser/server disagreement, each producing plausible-but-different prices:

1. The derate was rounded to 4dp on export. It scales the entire supply curve, so a
   2.4e-5 shift moved the intersection to a different price step.
2. Block MW was rounded to 3dp after merging. Virtuals contribute thousands of blocks
   per hour and the accumulated error crossed clearing ties.
3. **An exact-tie knife-edge in the clearing test itself** — a real bug in the Python
   engine, not just the port. Because δ is *defined* as `demand(p*)/supply(p*)`, the
   identity `δ·supply == demand` holds exactly at the realised price, so the
   feasibility comparison sat on a floating-point edge precisely where it mattered and
   resolved by summation order. A tie means the market clears, so both engines now
   admit it explicitly with the same tolerance.

The check is a script, and it covers every derate mode and a set of scenario edits on
every exported hour: `python src/verify_engine_port.py`. Prices must be identical, not
close. Run it after any change to either engine and before publishing a re-exported bundle.

To rebuild the bundle: `python src/export_static.py` (writes `web/public/data/`).

> The committed bundle is current: the hour files carry the fitted δ for all three modes,
> `cf_virtual.json` is the full-year three-mode result, `cf_modes_sample.json` is the
> same check on the 120 bundled hours, and the price setter and bidder influence tabs are
> `physical_only` runs.

## Running it

```bash
python3 -m venv .venv && ./.venv/bin/pip install -r requirements.txt
brew install libomp                     # LightGBM needs OpenMP on macOS

# build derived tables (a few hours; reads ~4 GB of source parquet)
./.venv/bin/python src/ingest/build_bids.py
./.venv/bin/python src/ingest/build_virtuals.py
./.venv/bin/python src/ingest/build_system.py
./.venv/bin/python src/ingest/build_prices.py

# train
./.venv/bin/python src/models/build_features.py
./.venv/bin/python src/models/train_system.py
./.venv/bin/python src/models/build_nodal.py

# analysis
./.venv/bin/python src/analysis/counterfactual.py --what virtual      # all three derate modes
./.venv/bin/python src/analysis/counterfactual.py --what sc           # --derate-mode, default physical_only
./.venv/bin/python src/analysis/counterfactual.py --what res --stride 6
./.venv/bin/python src/analysis/price_setter.py --level sc            # likewise

# checks that need only the committed bundle
./.venv/bin/python -m pytest tests
./.venv/bin/python src/verify_engine_port.py     # Python vs TypeScript engine (needs `npm ci` in web/)

# serve
./.venv/bin/python -m uvicorn src.api.main:app --port 8000   # API
cd web && npm install && npm run dev                          # UI on :5180

# or both at once
./run.sh
```

Raw inputs are read from `$CAISO_DATA` (default: `../caiso-bidding-app/caiso-data`).

`build_features.py` writes one fitted δ per mode (`delta`, `delta_physical_only`,
`delta_symmetric`), so a `features_hourly.parquet` built before the modes existed must be
rebuilt before the counterfactuals will run. The virtual counterfactual prints, per mode:
unweighted mean, median, load-weighted mean, share of hours positive, the annual dollar
effect, hours skipped (no valid δ), breakdowns by month and hour of day, and the mean net
virtual position before and after the derate. `--derate-mode all_supply` keeps the original
file names, so the published numbers stay reproducible; other modes write suffixed tables
(`influence_sc_physical_only_agg.parquet`).

## Who sets the price, and who moves it

These are different questions and the data separates them sharply. A bidder is **marginal**
when their block sits exactly at the clearing price; **pivotal** when removing them moves it.

> Everything in this section is computed under the default `physical_only` derate. Who is
> *marginal* does not depend on the treatment, since every mode clears back onto the
> published price: the class shares below are identical to the earlier `all_supply` run.
> Who is *pivotal* does depend on it, and those figures changed.

By resource class, share-weighted over 8,734 hours:

| Class | Share of price-setting hours | Avg price when setting |
|---|---:|---:|
| GENERATOR | 51.3% | $39.20 |
| **VIRTUAL** | **46.8%** | $34.79 |
| INTERTIE | 1.7% | $37.32 |
| LOAD | 0.2% | $40.80 |

**Convergence bids are the marginal unit in nearly half of all hours** — despite being tiny
at the margin (2-15 MW, against 35-230 MW for generators). They are numerous and finely
priced, so they land exactly on the intersection. The margin is uncontested ~88% of the
time, and the demand side sets the price in ~10% of hours.

But being marginal is not the same as mattering:

| Bidder (SC) | Class | Hours marginal | Hours pivotal | Mean abs impact |
|---|---|---:|---:|---:|
| V186155 | virtual | 856 | 6,486 | $0.57 |
| 187496 | generator | 699 | 8,564 | $1.09 |
| 245368 | generator | 574 | 8,616 | $2.65 |
| 139213 | generator | 532 | 8,697 | $3.98 |

The top virtual sets the price more often than any physical bidder, yet removing it moves
the price by $0.57 on average — it is individually replaceable. The generator sets the price
less often but is worth seven times as much when withdrawn. **Price formation lives closer
to *marginal*; market power lives closer to *pivotal*.**

Impact is the price with the bidder minus the price without it, averaged over the hours
where the two differ. Under `physical_only`, 134 of the 161 virtual participants lower the
price on average and 27 raise it, which matches the full-year counterfactual. Under
`all_supply` the individual signs were biased upward for the same reason the aggregate was.

Patterns worth a closer look (flagged, not explained):

- **Offsetting positions.** About two thirds of the virtual MW submitted in pivotal hours
  is matched by the same participant's bids on the other side in the same hour. Several
  large participants are almost perfectly two-sided: V190212 (355 MW supply / 337 MW
  demand), V158679 (356 / 334), V146301 (541 / 498), V697744 (379 / 350).
- **Large impact from a nearly flat book.** V172906 has the largest price impact of any
  virtual participant ($0.70 mean absolute, pivotal in 7,644 hours) while its supply and
  demand bids offset 91% by volume.
- **Direction against the book.** V186155 submits more than twice as much virtual supply
  as demand (870 MW against 379 MW) yet its presence *raises* the price by $0.17 on
  average. It is also the most frequent price setter in the market.
- **Paired positions across two nodes.** At the participant-and-node level (every 6th
  hour), the largest virtual impacts come in mirrored pairs: V158679 offers about 630 MW
  of virtual supply at node 878911 and bids about 750 MW of virtual demand at node 695510;
  V146301 holds almost the same pair (720 MW / 740 MW), and V622161 a smaller one
  (315 MW / 315 MW). Each leg moves the system price by $1.2-1.4 in the hours it is
  pivotal, in opposite directions. Three participants holding the same two-node spread
  is the kind of pattern this single-price model cannot evaluate: the position is a bet
  on the price difference between the two nodes, which the surrogate does not clear.

> Keying matters here. Virtual bids carry no resource id, so a resource-level ranking that
> keys them by `PSEUDO_SC_ID` compares 164 virtual entities against 3,164 physical ones and
> hands virtuals a spurious lead. The like-for-like analogue of "one unit's bid at one
> location" is `(PSEUDO_SC_ID, PSEUDO_NODE_ID)`, which is what `owner_level='res'` uses.

## Data corrections applied

Three defects in the raw extract that materially change the answer if left alone:

- **~14% duplicate bid rows** from overlapping scraper date ranges. Left in, they
  double-count capacity in the supply stack.
- **Multi-hour bid windows.** A single row may cover 2–24 hours; each is expanded to one
  row per clock hour.
- **Self-schedules live in a different timestamp column pair** (`TIMEINTERVALSTART_GMT`)
  and carry no curve. Missing them silently drops 2.7M price-taker rows — 188 TWh of
  must-take load and 94 TWh of must-run supply.

Timestamps are normalised to **naive UTC** everywhere; the sources disagree (bids store an
ISO string with offset, virtuals and LMP store bare timestamps), and joining them
unnormalised silently misaligns the tables by eight hours.

## Limitations

- **The price effect of virtual bids depends on the derate treatment.** The originally
  reported +$1.42/MWh comes from discounting virtual supply but not virtual demand; with
  the two sides treated alike the full-year effect is negative (above). The size remains
  treatment-dependent.
- **No procurement cost.** What is measured is the day-ahead *system energy price*, and,
  weighted by ISO load, a day-ahead energy cost effect. There are no real-time prices
  (15-minute FMM, which is what virtual bids settle against, or 5-minute RTD), no uplift
  (bid cost recovery, residual unit commitment), no congestion costs and no virtual-bidder
  profits anywhere in this repository. Total cost to load — day-ahead purchases plus
  real-time imbalance plus uplift, per MWh served — is the quantity that would answer
  "does virtual bidding lower procurement cost", and it cannot be computed here.
- **Commitment is frozen.** δ is held fixed in every counterfactual, so neither the claimed
  benefit of virtual bidding (better commitment) nor the claimed harm (extra commitment
  bought back through uplift) can appear.
- **No network model.** The engine has no topology, PTDFs or constraints, so the
  counterfactuals are rigorous for the *system* energy price only. Nodal congestion
  effects reach the answer through the statistical basis model, not through structure.
- **Virtual bids cannot be placed on the real network.** Apart from hubs and load
  points (see [Anonymity](#anonymity)), pseudo-nodes are left masked here, so virtuals enter the system curve in aggregate and reach
  the nodal model only as distribution statistics (concentration, breadth, largest net
  position).
- **The "no virtuals" nodal case is an extrapolation.** The basis model has never seen an
  hour with zero virtual volume.
- **δ absorbs everything the engine omits.** It is a real, stable, measurable quantity,
  but it is a summary of several distinct physical effects, not one of them.
- Load enters as the cleared day-ahead schedule rather than the forecast available before
  the market ran, which flatters live-forecasting accuracy somewhat.

## Layout

```
src/
├── config.py            paths, price band, market constants
├── db.py                DuckDB connection (forces UTC)
├── ingest/              raw parquet -> derived tables
├── engine/              merit-order clearing + derate calibration
├── models/              feature build, system models, nodal basis model
├── analysis/            counterfactuals, leave-one-out influence, per-mode summaries
├── api/                 FastAPI service
└── verify_engine_port.py  Python vs TypeScript engine, every exported hour and mode
tests/                   derate modes, cost weighting, port parity (bundle only)
web/                     React + TypeScript UI
```
