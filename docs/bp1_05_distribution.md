# The offsetting distribution at location prices, 2024 and 2025 (BP1-05)

CAISO day-ahead market, calendar 2024 and 2025. This is follow-up item BP1-05 of the
bidder-pattern write-up (`docs/bidder_patterns.md`, pattern 1: participants whose virtual
supply and demand largely cancel), tracked in caisopeia #1879. It replaces the write-up's
chart `docs/img/bp1_offset_distribution.svg` with `docs/img/bp1_05_offset_distribution.svg`.

> **Identification policy (BP-07).** Only trading hubs and load aggregation points may be
> named. Here they appear only as a class ("hub"), except for the two BP4 locations in
> the reconciliation table. Participant codes are the public feed's pseudonyms, and no
> participant is named. A balanced book is a pattern to explain, not a finding, and
> nothing here clears anyone.

## What changed from the first chart

The first chart judged every bid against the hourly system energy price (MCE) and
covered 2025 only. This one changes three things:

1. **Each location's own price.** A bid clears against the day-ahead LMP at its own
   location when caisopeia's crosswalk names that location, and against MCE otherwise.
   This is BP-03's rule, applied the same way to both years.
2. **2024 added.** It uses BP-05's 2024 bids in the 2025 form.
3. **Split by location class.** "Hub" means the three trading hubs (on-peak and off-peak:
   6 locations) and the four default load aggregation points (DLAPs). "Node" means
   everything else: individual pricing nodes, other aggregated nodes such as `POD_*`
   resource aggregates, and locations the crosswalk does not name. All ten hub and DLAP
   locations are named in both years. The script checks this, so no hub can be hiding
   among the unnamed locations.

![Distribution of virtual participants by offsetting share, 2024 and 2025](img/bp1_05_offset_distribution.svg)

**Run.** `CAISOPEIA=<caisopeia on main> .venv/bin/python src/analysis/bp1_05_distribution.py`
took 67 s, with a 4.5 GB maximum resident set and a 4.75 GB peak footprint (measured
2026-12-10). `--skip-2024-build` reuses the 2024 clearing table. Outputs, all gitignored:
- `data/derived/nodal_clearing_2024.parquet` and `nodal_clearing_2024_reconciliation.json`:
  2024 in BP-03's schema;
- `data/derived/bp1/bp1_05_participants.parquet`: participant × year × basis;
- `data/derived/bp1/bp1_05_summary.json`.

The chart is committed. The rules are tested in `tests/test_bp1_05_distribution.py`.

**Inputs**, all read-only:
- 2025: BP-03's `nodal_clearing_2025.parquet`.
- 2024: BP-05's `virtuals_hourly_2024.parquet` and `mce_hourly_2024.parquet`, plus three
  caisopeia files: `data/processed/cb_bid_node_crosswalk_2024.parquet`, the 2024 grid
  day-ahead LMP `data/raw/pnode/vb0_06_dam_lmp_2024.parquet` (#1094), and the published
  2024 net cleared awards `data/processed/cb_clr_awards_2024.parquet`.

## The 2024 clearing reconciles as well as 2025's

The estimated net cleared MW per named location and hour was compared with the
published net award, using BP-03's tolerance of 0.1 MW. The 2025 column is BP-03's.

| | 2024 | 2025 |
|---|---:|---:|
| Named location-hours compared | 13,346,280 | 13,465,804 |
| Within 0.1 MW, location price | **98.6 %** | 97.8 % |
| Within 0.1 MW, system price | 90.3 % | 88.7 % |
| Relative absolute error, location price | **4.3 %** | 4.3 % |
| Relative absolute error, system price | 20.4 % | 18.6 % |
| Correlation, location price | 0.998 | 0.996 |
| Relative error at DLAP_PGAE, location price | 2.6 % | 4.0 % |
| Relative error at TH_NP15 on-peak, location price | 5.5 % | 3.8 % |

In 2024, 98 of 3,448 masked locations are unnamed and are judged at MCE. They carry
3.4 million of 65.3 million cleared MWh.

## The distribution

Offsetting share = 2 × Σ_h min(S_h, D_h) / Σ_h (S_h + D_h). S_h and D_h are the
participant's cleared supply and demand in hour h, summed over all its locations.
Participants who cleared nothing are left out: 3 in 2024 and 2 in 2025.

**Participants per 10 % bin**

| Offsetting share | 0–10 | 10–20 | 20–30 | 30–40 | 40–50 | 50–60 | 60–70 | 70–80 | 80–90 | 90–100 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2025, location price | 41 | 11 | 12 | 4 | 10 | 10 | 10 | 11 | 11 | **42** |
| 2025, system price | 40 | 14 | 5 | 7 | 12 | 9 | 11 | 11 | 10 | 43 |
| 2024, location price | 48 | 12 | 6 | 10 | 7 | 6 | 10 | 10 | 6 | **38** |
| 2024, system price | 43 | 13 | 7 | 8 | 11 | 7 | 10 | 10 | 6 | 39 |
| *first chart (2025, system price)* | *41* | *14* | *8* | *6* | *10* | *10* | *10* | *12* | *9* | *42* |

**Share of the year's cleared virtual MWh per bin (%)**

| Offsetting share | 0–10 | 10–20 | 20–30 | 30–40 | 40–50 | 50–60 | 60–70 | 70–80 | 80–90 | 90–100 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2025, location price | 2.9 | 3.3 | 3.4 | 6.9 | 6.2 | 2.9 | 5.0 | 6.4 | 7.3 | **55.7** |
| 2025, system price | 2.6 | 3.7 | 2.9 | 7.0 | 6.8 | 4.3 | 5.9 | 4.2 | 9.9 | 52.7 |
| 2024, location price | 4.1 | 4.2 | 2.3 | 6.2 | 9.8 | 4.4 | 4.6 | 3.9 | 6.7 | **53.8** |
| 2024, system price | 3.2 | 5.3 | 1.9 | 4.7 | 13.3 | 4.8 | 3.3 | 7.7 | 4.6 | 51.3 |
| *first chart* | *2.5* | *3.8* | *4.5* | *7.1* | *5.4* | *5.1* | *4.6* | *8.6* | *9.1* | *49.1* |

| | 2024 | 2025 |
|---|---:|---:|
| Participants with cleared volume | 153 | 162 |
| Above 90 % offsetting (location price) | 38 | 42 |
| of which above 99 % | 8 | 8 |
| Their share of cleared MWh | 53.8 % | 55.7 % |
| Market-wide offsetting share | 74.4 % | 77.3 % |
| Cleared virtual MWh (gross, location price) | 65.3 M | 96.0 M |

**What it shows.**
- **The two camps survive the correction, and they were there in 2024.** The bimodal
  shape is the same at the location price and in both years. 41–48 participants bet one
  way, and 38–42 are almost perfectly balanced. The balanced camp holds just over half of
  cleared volume in both years.
- **The location price makes the balanced camp slightly smaller and slightly heavier.**
  In each year exactly one participant drops below 90 %, and none rises above it. The
  camp's share of cleared MWh goes up by 2.5–3 points. Less volume clears overall at the
  location price (−6.2 % in 2025, −6.4 % in 2024), and almost all of the loss is outside
  the camp: in 2025 it loses 0.52 M of its 54.0 M MWh, against 5.86 M of 48.4 M MWh for
  everyone else (2024: 0.45 M of 35.5 M against 3.99 M of 34.2 M).
- **The camp persists from year to year.** Of 2025's 42 balanced participants, 33 were
  active in 2024 and 25 were balanced then too. So most of the 2025 camp is not new. A
  pattern that has run for two years means something different from a new one (BP-05).

### 42 or 43, settled

`docs/bp1_offsetting.md` counted 43 balanced participants in 2025 on the system-price
basis (BP-09's checkpoints). This script's system-price arm gives the same 43 shares:
the largest difference on any of them is 7 × 10⁻¹⁵. **At each location's own price there
are 42.** The 43rd is **866816**, at 94.5 % on the system price and 89.6 % on the location
price. It is BP1-01's one `thin` participant (1 active month, 16,106 MWh). In 2024 the
participant that drops out the same way is 140462 (92.1 % → 88.4 %).

The first chart's 42 was a different number that happened to be equal. It was on the
system price too, but its histogram differs from this script's system-price arm in
nearly every bin (see the italic row above). It was built from `node_hour/` positions by
`bidder_patterns.py`, and that difference was not traced. BP3's VB-2 paste block quotes
43 participants and 54.2 % "at location prices" (`docs/bp3_v186155.md`). This
measurement, on the post-#1877 crosswalk and BP-03's clearing table, gives 42 and 55.7 %.
The paste block should carry these figures.

## Hubs against individual nodes

A participant's offset splits exactly into three parts, because min is superadditive:
supply and demand both at hubs, both at nodes, or one at each ("across").

| | 2024 | 2025 |
|---|---:|---:|
| Hub share of all cleared MWh | 46.4 % | 46.2 % |
| Hub share, balanced participants | 50.5 % | 53.2 % |
| Hub share, everyone else | 41.6 % | 37.4 % |
| **Market offset volume: within hubs** | 37.6 % | 38.4 % |
| **within nodes** | 49.2 % | 45.9 % |
| **across classes** | 13.2 % | 15.6 % |
| Balanced participants' offset: within hubs / within nodes / across | 43.9 / 42.8 / 13.3 % | 45.1 / 37.8 / 17.1 % |
| Hub volume offset within hubs | 60.3 % | 64.2 % |
| Node volume offset within nodes | 68.3 % | 66.1 % |

**Balanced books by where the offset sits.** A book is `hub` if at least 80 % of its
offset is within hubs, `node` if at least 80 % is within nodes, and `mixed` otherwise.
The threshold was set before looking at the data.

| | 2024 participants | 2024 share of balanced MWh | 2025 participants | 2025 share of balanced MWh |
|---|---:|---:|---:|---:|
| hub | 10 | 12.3 % | 6 | 21.6 % |
| node | 12 | 18.6 % | 12 | 19.2 % |
| mixed | 16 | 69.1 % | 24 | 59.2 % |

**What it shows.**
- **Offsetting is not only a hub phenomenon.** About half the market's offset volume is
  supply and demand both at individual nodes, and only about 38 % is both at hubs or
  DLAPs. Balanced participants lean toward hubs: 53 % of their 2025 volume is at hubs,
  against 37 % for everyone else.
- **Most balanced volume is in mixed books.** Mixed books hold 59–69 % of balanced
  volume: participants that offset at hubs and at nodes, with 13–17 % of their offset
  across the two classes, such as a sale at a node against a purchase at a DLAP. The
  pure-hub books are few: 6 in 2025, holding 21.6 % of balanced volume. All six are
  BP1-01 `concentrated` books, and five of them have BP4's pair (DLAP_PGAE → TH_NP15
  on-peak) as their largest pair. The other 13 participants whose largest pair is BP4's
  are `mixed` here, so the BP4 pair does not on its own make a book a hub book.
- **For BP1-03 and BP1-04,** this means the CRR and charge-avoidance tests cannot stop at
  hub pairs. A node–node or node–hub pair can be offset just as exactly.

## Limits

1. **Same-hour offsetting only.** A sale in one hour against a purchase in the next does
   not count, as in the first chart and BP1-01.
2. **Unnamed locations are judged at MCE.** That is 98 locations (3.4 M MWh) in 2024 and
   96 (6.3 M MWh) in 2025. They count as "node" in the class split. No hub or DLAP is among
   them (checked).
3. **The reconstruction error is stated, not removed.** It is about 4 % relative error per
   named location-hour in both years. BP-03's table and this one rest on the same clearing
   rule.
4. **Each year uses its own crosswalk.** No masked location is compared between years.
   Only the participant codes are matched across years, and those persist (BP-05).
