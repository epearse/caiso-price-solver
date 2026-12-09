# Issues: following up the four bidder patterns

Companion to [bidder_patterns.md](bidder_patterns.md). `BP-nn` issues are shared groundwork
that more than one pattern needs and should be done first. `BP1-nn` to `BP4-nn` are specific
to one pattern.

Filed in `caisopeia` on GitHub as grouped issues, each code a checklist item:

| Codes | Issue |
|---|---|
| BP-01, BP-03 to BP-09 | #1878 |
| BP-02 | #1876, #1877 |
| BP1-01 to BP1-05 | #1879 |
| BP2-01 to BP2-06 | #1880 |
| BP3-01 to BP3-07 | #1881 |
| BP4-01 to BP4-07 | #1882 |

As filed, BP-01 covers 2025 and the 15-minute real-time price only (the 5-minute price is
not what virtual bids settle on), and BP-04 covers per-participant and 2025 results,
building on `caisopeia` #1868.

## Order of work

| Step | Issues | Why first |
|---|---|---|
| 1 | BP-07 | A policy decision. It governs what the other issues may write down. |
| 2 | BP-01, BP-02 | Data and a correction. Every profit test needs BP-01; every location name needs BP-02. |
| 3 | BP-03, BP-04 | Built on step 2. BP-04 is the single table most pattern issues read from. |
| 4 | BP-05, BP-06, BP-08, BP-09 | Independent of each other. |
| 5 | BP4, then BP1, BP3, BP2 | BP4 has the most volume and the clearest open question. BP2 currently looks most benign. |

What each pattern needs from the shared issues:

| | BP-01 prices | BP-02 locations | BP-03 nodal clearing | BP-04 P&L | BP-05 history | BP-06 CRRs | BP-07 policy | BP-08 uplift | BP-09 pairs |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| BP1 | ● | ● | ● | ● | | ● | ● | ● | ● |
| BP2 | ● | ● | ● | ● | ● | ● | ● | | |
| BP3 | ● | ● | ● | ● | ● | | ● | | |
| BP4 | ● | ● | ● | ● | ● | ● | ● | ● | ● |

## What the sibling project (`caisopeia`) already holds

| Issue | Already there | Still missing |
|---|---|---|
| BP-01 prices | The node-level profit pipeline for **2024** (`vb0_07_pnl_*_2024`, reconciled to the monitor's annual figure), with the real-time pull code; 15-minute hub prices | The same for 2025 |
| BP-02 locations | Crosswalks for 2024 and 2025; published cleared awards for both years | The megawatt-based fix for hubs and load points |
| BP-03 nodal clearing | Cleared awards by real location and hour (the reconciliation target) | Per-participant cleared positions |
| BP-04 profit and loss | By location and hour for 2024, not by participant | By participant; 2025 |
| BP-05 history | 2024 participant-by-location monthly volumes (`cb_bid_sc_node_monthly_2024`) | 2024 bids at hourly, price-level detail |
| BP-06 CRRs | Holdings, net positions, holder names, the dual-registration flag | July to December 2025 |
| BP-07 policy | Archived rosters of registered entities; the measured result that virtual participants cannot be named | The policy decision |
| BP-08 uplift | Nothing found | All of it |
| BP2-03 outages | Outage filings with timestamps (`ptdo_outages`) | — |

---

## Shared groundwork

### BP-01 Ingest 2025 real-time prices at the virtual-bidding locations
**Why.** A virtual position settles on the day-ahead price minus the real-time price. The
repository holds day-ahead prices only, so no profit or loss can be computed for any
pattern. This blocks more than anything else.
**Do.**
- Pull 15-minute real-time prices for 2025 with all components (energy,
  congestion, loss), for every location that has virtual bids, including the hubs and load
  aggregation points.
- Check first whether the sibling project already holds them (`scripts/vb0_07_pnl.py`,
  `scripts/vb0_02_price_coverage.py`) and reuse that pull rather than repeating it.
- Build an hourly real-time price per location on the same UTC hour key as
  `node_hour/`, handling the 23- and 25-hour days.
**Done when.** `data/derived/` has an hourly day-ahead-minus-real-time table by location
and component, with coverage reported.

### BP-02 Correct the location crosswalk for aggregate locations
**Tracked in `caisopeia`** as #1876 (unresolved rows carry a fallback name; audit of
readers; 2024 check) and #1877 (megawatt-based resolver; re-run both years).
**Why.** The 2025 crosswalk names masked locations 878911 and 695510 as the San Diego load
point and the ZP26 hub, graded "ambiguous". Matching hourly megawatts against published
cleared awards identifies them as the PG&E load point and the NP15 on-peak hub with
correlation 0.995. The crosswalk matches on *when* a location is present, which cannot
separate locations present in every hour. Those are exactly the hubs and load points, which
carry 64% of cleared virtual volume in this data.
**Do.**
- For every masked location graded "ambiguous" or "mw_refused" (422 of 3,519), correlate
  its estimated hourly net cleared megawatts with published net cleared megawatts at every
  candidate real location; accept a match only with a clear margin over the runner-up.
- Record the correlation, the runner-up and the margin alongside the existing grade.
- Send the result back to the sibling project: its `VB-3` screen resolves both ends for
  only 75 of 54,187 CRR paths for this reason.
**Done when.** Every aggregate location has a megawatt-verified name or a recorded reason
it could not be verified. Six are already verified: 878911, 695510, 186976 (NP15 off-peak),
575611 (SP15 on-peak), 266327 (SP15 off-peak), 715108 (SCE load point).

### BP-03 Judge "cleared" against each location's own price
**Why.** Every estimated cleared figure so far uses the hourly system energy price. A bid
clears against the price at its own location, which differs when there is congestion. The
error is largest for exactly the bids BP3 is about: sell offers designed to trade on local
price spikes.
**Do.**
- Join each bid to the day-ahead price at its resolved location (needs BP-02).
- Reconcile the reconstructed net position per location-hour against published net
  cleared awards; report the error. On the two BP4 locations the system-price version is
  already within about 150 MW on roughly 1,500.
- Keep the system-price version for locations that do not resolve, flagged.
**Done when.** `src/analysis/bidder_patterns.py` produces a cleared-position table by
participant, location and hour, with a stated reconciliation error.

### BP-04 Profit and loss by participant, location and month
**Why.** Every "suspicious or benign" test in the write-up turns on whether a position
makes or loses money on its own terms, and for how long.
**Do.**
- Cleared megawatts (BP-03) times day-ahead minus real-time price (BP-01), signed by
  side, by component.
- Report both tails, not a ranking by profit: sustained losses are the signature of a
  position paid for elsewhere; sustained outsized gains are the signature of an
  information or price-setting advantage.
- Sanity-check the market total against the monitor's published annual figure for net
  convergence-bidding revenue.
**Done when.** One table gives profit and loss per participant, location, month and price
component, and the total is within a stated tolerance of the published figure.

### BP-05 Two-year participant history, 2024–2025
**Why.** Participant numbers persist: 123 of the 164 numbers active in 2025 are in the
2024 file, including every one discussed. A pattern that is new in 2025 means something
different from one that has run for years, and V186155 changed sharply in mid-2025.
**Do.**
- Ingest the 2024 convergence-bid file into the same derived tables.
- Per participant and month: submitted and cleared megawatts by side, locations used,
  offsetting share, distance of bids from the price.
- Detect entries, exits and abrupt changes; list them with dates.
**Done when.** A monthly panel for 2024–2025 exists with a list of dated behavioural
breaks.

### BP-06 CRR holdings joined to virtual locations
**Why.** Three of the four patterns ask whether a CRR benefits from the virtual position.
The CRR data on hand stops at June 2025 and uses a single NP15 hub name where the virtual
data distinguishes on-peak and off-peak.
**Do.**
- Extend CRR holdings and net positions through December 2025.
- Map the on-peak and off-peak hub locations to the CRR hub name and time-of-use.
- For every pair of locations with a large virtual position: holders, megawatts and
  direction of CRRs on that path and on paths touching either end; the ratio of CRR
  megawatts to virtual megawatts; which holders are also registered convergence bidders.
- State plainly what cannot be done: a virtual participant number cannot be linked to a
  CRR holder code.
**Done when.** For each flagged pair there is a table of CRR exposure by direction with
the megawatt ratio, through December 2025.

### BP-07 Decide the identification policy, and record what identification can reach
**Why.** The README says pseudo IDs are never mapped to named plants, nodes or
participants. The write-up names two aggregate locations and the user has asked for
participants to be identified where possible. These conflict.
**Do.**
- Decide: keep the policy and move location names to a private note, or amend the README
  to allow aggregate location names (hubs, load points) while still never naming
  participants or plants.
- Write down what is and is not possible, once: locations resolve; virtual participants
  cannot be named from public data because no convergence-bid feed carries a name at any
  level; the de-anonymisation engine does not apply because virtual bids have no physical
  records; the candidate set is CAISO's published list of convergence bidding entities.
- Record the evidence standard for any future circumstantial identification (dated
  registration changes and the like) so that it is never presented as a match.
**Done when.** The README states the policy the documents actually follow.

### BP-08 Make-whole cost allocation and what a balanced book avoids
**Why.** CAISO allocates part of its day-ahead make-whole costs to net virtual demand. A
participant whose supply and demand cancel pays none. That is a possible reason for a
perfectly balanced book that has nothing to do with a price view.
**Do.**
- Obtain the published allocation rates for the relevant charges by day or month.
- For each participant: the charge on its actual net position against the charge its
  demand leg alone would have drawn.
- Compare the saving with trading profit from BP-04.
**Done when.** A per-participant estimate of charges avoided by offsetting, with the
allocation rule cited.

### BP-09 Find every location pair, not just the one we noticed
**Why.** BP4 was found by accident in a table sorted by price impact. BP1 says half of all
virtual volume is in balanced books, so there are other pairs.
**Do.**
- For each participant-hour, match supply locations to demand locations and accumulate
  volume by pair.
- Rank pairs by volume, number of holders and concentration.
- Add tests for the offsetting-share and pairing definitions in
  `tests/`.
**Done when.** A ranked table of location pairs with holders, volume and hours.

---

## BP1. Offsetting positions

### BP1-01 Catalogue each balanced participant's pairs and their stability
For the 42 participants above 90% offsetting: which pairs, what share of the book each
pair is, and whether the pairs change month to month. Depends on BP-09, BP-02.
**Done when.** A table per participant, plus a classification into "fixed structure" and
"moves with prices".

### BP1-02 Profit and loss of each pair, leg by leg
For every major pair: profit on the supply leg, the demand leg and the two together, by
month. Flag pairs that lose money in more than half of months. Depends on BP-04.
**Done when.** Pairs are ranked by persistence of loss and of gain.

### BP1-03 CRR exposure at each pair's ends
Apply BP-06 to the pairs from BP1-01. Flag pairs where CRR megawatts on the benefiting
direction exceed the virtual megawatts.
**Done when.** A short list of pairs that pass both this test and BP1-02's loss test, or a
recorded null.

### BP1-04 Is exact balance chosen to avoid charges
For participants above 99% (V622161, V188821 and similar): compare trading profit with
charges avoided (BP-08). Test whether balance tightens on days when the charge is high.
**Done when.** A statement, per participant, of whether avoided charges exceed trading
profit.

### BP1-05 Extend the distribution
Redo the offsetting chart on cleared megawatts at each location's own price (BP-03), for
2024 as well (BP-05), and split by hub or load point against individual nodes.
**Done when.** The chart in the write-up is replaced with the corrected version and a
2024 comparison.

---

## BP2. V172906: large impact from a nearly flat book

### BP2-01 Profit and loss against a naive forecast
By location and month. Benchmark: what the same ladder centred on a simple public forecast
(yesterday's real-time price, same hour) would have earned. Depends on BP-04.
**Done when.** Profit per megawatt-hour with the benchmark beside it, and the share of
locations in profit.

### BP2-02 Recover the centre price and test its skill
The centre of each ladder is the participant's implied forecast. Extract it per location
and hour. Test whether it predicts the real-time price better than the day-ahead price
did, and whether its skill is uniform or concentrated at a few locations.
**Done when.** A skill score by location, with any locations of outlying skill listed.

### BP2-03 Event study around outage filings
At its 50 largest individual locations: does the centre price or net position move in the
profitable direction before nearby outages become public? Needs outage filings with
timestamps from the sibling project.
**Done when.** An abnormal-return estimate in the pre-publication window with a placebo.

### BP2-04 One-sided locations and CRR paths
Find locations where its cleared position is persistently one way despite the two-sided
ladder. Join those to CRR paths (BP-06).
**Done when.** A list of persistently one-sided locations with CRR exposure, or a recorded
null.

### BP2-05 Compare with the partial imitators
Run BP2-01 and BP2-02 on V233445, V365711, V214147, V441513, V189087 and V203095. If
V172906's skill is ordinary among them, the pattern closes.
**Done when.** A side-by-side table.

### BP2-06 Why it is pivotal so often
Measure how many megawatts it has within one bid step of the clearing price each hour, and
confirm that this, rather than position size, explains 7,644 pivotal hours.
**Done when.** Pivotal frequency is shown as a function of megawatts near the margin for
all participants, with V172906 on the line or off it.

---

## BP3. V186155: mostly supply submitted, mostly demand cleared

### BP3-01 Redo the split at each location's own price
The system-price split says 9% of supply and 50% of demand clears. Its sell offers are
built to trade on local spikes, so the true supply share is probably higher. Depends on
BP-03.
**Done when.** The split table in the write-up is replaced, with cleared megawatts by
month.

### BP3-02 Profit and loss, split at the June change
By month, by side, and separately for hours in which it set the price. Depends on BP-04.
**Done when.** A monthly series showing whether the change improved or worsened its
results.

### BP3-03 Date the change and look for a cause
Daily series of submitted supply, locations used and bid distance from price. Find the
break dates (June, and the October jump to 2,000-plus locations). Compare with dated
public events: changes to CAISO's list of convergence bidding entities, credit policy
changes, tariff changes, market notices. Use 2024 as a baseline (BP-05).
**Done when.** Break dates to the day, with a list of coincident public events and an
explicit statement that coincidence is not identification.

### BP3-04 Compare submitted megawatts with the published nodal limits
The sibling project found submitted bids exceed the published limit in 24% of
node-hours. Test whether this participant's ladder, and those of V143600 and V214147,
account for it.
**Done when.** Share of limit exceedances attributable to each ladder participant.

### BP3-05 Does it benefit from the prices it sets
In the 856 hours where it is marginal: is its net cleared position on the side that gains
from the price landing where it did, more often than chance?
**Done when.** A test against a placebo of hours where a different participant with a
similar position was marginal.

### BP3-06 The far-out-of-the-money ladders
V143600 (1,524 MW an hour at a median $615 above the price), V214147 ($103 above) and
V184269 ($409 above, 911 hours). In which hours do they clear, what do they earn then,
and what would they owe in an adverse hour? This is the credit-exposure question in the
taxonomy (`VB-6`).
**Done when.** Cleared hours and worst-case hourly exposure for each.

### BP3-07 Propose the additions to the exploit taxonomy
Draft the four additions listed in the write-up for `caiso_exploits.tex`: the
out-of-the-money ladder screen, megawatt-based resolution of aggregate locations, the
population figure for `VB-2`, and behavioural breaks as a screen.
**Done when.** A patch to the taxonomy is ready for review.

---

## BP4. The PG&E load point against the NP15 hub

### BP4-01 Did the pair make money, and did the gap close
Day-ahead gap minus real-time gap, hourly, with the pair's volume. Profit and loss by
participant and month. Depends on BP-01, BP-04.
**Done when.** The annual profit of the pair is stated, by participant, with the monthly
series of the gap.

### BP4-02 Does volume shrink the gap
Regress the day-ahead gap, and separately its congestion and loss parts, on the pair's
cleared megawatts, controlling for load, hour and season. A trade that corrects a
mispricing should shrink it.
**Done when.** An estimate of dollars of gap per 1,000 MW of pair volume, with its sign
and uncertainty.

### BP4-03 Are the large holders independent
Hourly positions of the 11 large holders. Correlate them pairwise after removing what the
day-ahead gap forecast explains. V158679 and V146301 hold similar megawatts in most months
from January to August and then diverge. Test entry and exit dates and step changes.
**Done when.** A matrix of residual correlations and a list of pairs that move together
beyond the common signal.

### BP4-04 CRR exposure in both directions, and at each end
Apply BP-06 to this path through December 2025. Separate rights that gain from a narrower
gap from rights that lose. Include rights that touch only one of the two locations.
Compare megawatts with the pair's 1,681 MW.
**Done when.** A table of CRR megawatts by direction and month against virtual megawatts,
and the list of holders who are also registered convergence bidders.

### BP4-05 The same structure at the other utilities and hubs
Southern California Edison's load point against the SP15 hub, San Diego's load point, the
ZP26 hub, and the off-peak hubs. Depends on BP-02, BP-09.
**Done when.** The BP4 summary table is reproduced for each utility and hub pair.

### BP4-06 What it costs or saves customers
The pair narrows the day-ahead gap between what generators are paid and what load pays.
Estimate the effect on what PG&E-area load pays day-ahead, on what hub-to-load-point CRRs
pay, and what the virtual holders collect. Keep the three figures separate.
**Done when.** Three annual dollar figures with their assumptions, none of them labelled
as procurement cost.

### BP4-07 Would CAISO's clawback rule have applied
The rule reduces CRR payments when the same entity's virtual bids move the constraint by
more than a threshold. Two of its inputs are not public. State which parts can be
evaluated for this path and which cannot.
**Done when.** A short note on what can and cannot be concluded.
