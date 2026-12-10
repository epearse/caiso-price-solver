# Four virtual-bidder patterns: what they are, and what would settle them

CAISO day-ahead market, calendar 2025. Follow-up to the four patterns flagged in the README
section "Who sets the price, and who moves it". The issue list that goes with this document
is [bidder_pattern_issues.md](bidder_pattern_issues.md).

> **Identification policy (decided 2026-12-09, issue BP-07).** This document names the two
> aggregate locations behind pattern 4, a load aggregation point and a trading hub. The
> README's Anonymity section allows that for hubs and load points only. No ordinary node,
> plant or participant is named here, and no participant can be from public data.

## Summary

| | Pattern | Where it stands after a closer look |
|---|---|---|
| BP1 | Participants whose buy and sell bids cancel out | Not an outlier: it is one of the two normal ways of trading. 42 of 162 participants are more than 90% offsetting at location prices and they carry 56% of all cleared volume (2024: 38 of 153, 54%). Almost none of it is at the same location, so these are bets on price *differences between locations*. |
| BP2 | V172906 moves the price most while holding little net position | Its bids are a ladder centred on the expected price at about 200 locations: buy below, sell above. That is what textbook convergence bidding looks like. No other participant does it at this scale. Lower concern, pending its profit record. |
| BP3 | V186155 bids mostly supply, yet its presence raises the price | Explained. Only 9% of its supply bids are priced low enough to clear, against 50% of its demand bids, so what actually clears is a net *purchase*. The open question is a sharp change in its behaviour from June. |
| BP4 | Three participants hold the same mirrored position at two locations | The two locations are the PG&E load aggregation point and the NP15 on-peak generation hub, the two busiest virtual locations in the market. 45 participants hold this pair, 11 of them at large scale. It is the most common virtual trade in California, not a three-party coincidence. The CRR question is still open and is the one worth chasing. |

Nothing here shows wrongdoing, and nothing here clears anyone. Every profit-based test below
is blocked on one thing this repository does not have: real-time prices (issue BP-01).

## Terms used

- **Virtual bid.** A purely financial bid in the day-ahead market. Nothing is generated or
  consumed. Whatever clears day-ahead is automatically reversed in the real-time market.
- **Virtual supply.** An offer to sell day-ahead and buy back in real time. It makes money
  when the day-ahead price is above the real-time price.
- **Virtual demand.** The reverse: buy day-ahead, sell back in real time. It makes money
  when real time is above day-ahead.
- **Participant.** A scheduling coordinator as CAISO publishes it: an anonymous number
  (`PSEUDO_SC_ID`). This repository adds a `V` in front for virtual bidders. 123 of the 164
  numbers active in 2025 also appear in the 2024 file, including all the ones discussed
  here, so a number is a stable identity even though it is not a name.
- **Submitted and cleared.** A participant submits a list of prices and quantities.
  Only the part priced on the right side of the clearing price actually trades: supply
  priced at or below it, demand priced at or above it. That part is "cleared". The rest
  is a standing offer that did not trade that hour. Cleared says nothing about profit:
  whether a cleared bid makes or loses money depends on the real-time price.
- **Offsetting share.** For one participant, in one hour, the smaller of its supply and its
  demand is the part that cancels. Summed over the year and expressed as a share of
  everything the participant did. 0% means all one way; 100% means every megawatt sold is
  matched by a megawatt bought.
- **Pivotal.** Removing the participant's bids changes the system price that hour.
- **Load aggregation point (DLAP).** The price a utility's whole customer load pays: an
  average over all the delivery points in that utility's area.
- **Trading hub.** An average over the generator locations in a region (NP15 is northern
  California), used as a reference price for contracts.
- **Congestion revenue right (CRR).** A financial contract that pays its holder the
  day-ahead congestion price difference between two named locations.

One caveat applies to every "cleared" number in this document: it is this project's
estimate, judged against the hourly *system* energy price, not the price at each location.
Where congestion is large the two differ. CAISO's own figures are called "published
cleared" below. Issue BP-03 replaces the estimate with the price at each location.

---

## BP1. Participants whose buy and sell bids cancel out

### What we saw

In the same hour, many participants both sell and buy virtual energy in nearly equal
amounts. Four were named as examples.

| Participant | Offsetting, submitted | Offsetting, cleared | Locations per hour | Note |
|---|---:|---:|---:|---|
| V146301 | 97% | 99% | 7 | among the largest traders in the market |
| V158679 | 96% | 96% | 5 | among the largest traders in the market |
| V190212 | 89% | 90% | 8 | |
| V697744 | 89% | 50% | 30 | small, active in only 504 hours |

### How unusual is it

It is not unusual. The chart counts participants by how much of their cleared volume
offsets itself. Each bid is cleared against the day-ahead price at its own location
(BP-03). For locations that cannot be named, it is cleared against the system price.
2024 is shown beside 2025. The full write-up, with the 2024 clearing's reconciliation to
published awards, is `docs/bp1_05_distribution.md` (BP1-05).

![Distribution of virtual participants by offsetting share, 2024 and 2025](img/bp1_05_offset_distribution.svg)

| Offsetting share | 0–10% | 10–20% | 20–30% | 30–40% | 40–50% | 50–60% | 60–70% | 70–80% | 80–90% | 90–100% |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Participants, 2025 | 41 | 11 | 12 | 4 | 10 | 10 | 10 | 11 | 11 | 42 |
| Share of cleared MWh, 2025 | 2.9% | 3.3% | 3.4% | 6.9% | 6.2% | 2.9% | 5.0% | 6.4% | 7.3% | 55.7% |
| Participants, 2024 | 48 | 12 | 6 | 10 | 7 | 6 | 10 | 10 | 6 | 38 |
| Share of cleared MWh, 2024 | 4.1% | 4.2% | 2.3% | 6.2% | 9.8% | 4.4% | 4.6% | 3.9% | 6.7% | 53.8% |

- **Two camps, in both years.** Participants split into those who bet one way (41 below
  10% in 2025, 48 in 2024) and those who are almost perfectly balanced (42 above 90% in
  2025, 38 in 2024). Three of the four examples sit in the balanced camp. V697744 does
  not: it is 55% offsetting at location prices.
- **The balanced camp is where the volume is.** In 2025 the 42 balanced participants are a
  quarter of the population and 56% of all cleared virtual volume. Market-wide, 77% of
  cleared volume is offset by the same participant in the same hour (74% in 2024).
- **The camp persists.** Of 2025's 42 balanced participants, 33 were active in 2024, and
  25 were balanced then too.
- **The location price changes little.** On the system price, 2025 has 43 balanced
  participants with 52.7% of volume. One participant (866816, active in a single month)
  is above 90% only at the system price. A first version of this chart, on the system
  price, showed 42 from a different histogram. `docs/bp1_05_distribution.md` gives both.
- **Not only hubs.** About half of the market's offset volume is supply and demand both at
  individual nodes. About 38% is both at trading hubs or load aggregation points, and
  13–16% is one of each. Of the 42 balanced books, 24 offset at both kinds of location,
  12 mostly at nodes and 6 mostly at hubs.
- **It is almost never at the same place.** Only 0.5% of volume is offset at the *same*
  location. A participant sells at one location and buys at another.

So what looked like "a book that cancels itself" is a bet on the *difference* between two
locations' prices. The participant does not care whether prices in general rise or fall,
only whether the gap between the two places is wider day-ahead than in real time.

### What the earlier "Limit" note meant

The first report measured offsetting on *submitted* megawatts and warned that this could
overstate it. A participant can submit a large sell offer at a very high price that almost
never trades. On paper it offsets their buying; in practice it does nothing. So a
"97% offsetting" figure on submitted bids might have been mostly padding.

The check has now been run on the full year rather than the 120-hour sample. For the
market as a whole the padding worry does not hold: offsetting is 67% on submitted bids and
75% on cleared bids, so the offsetting is real trading. For individual participants
it varies a great deal, which is why both columns are in the table above. V146301, V158679
and V190212 are the same on both measures. V697744 drops from 89% to 50%. V172906 (pattern
BP2) drops from 88% to 35%.

### What would make it suspicious

- **The pair loses money year after year.** A spread bet that reliably loses is not a
  price view. It is being paid for by something else, and the question becomes what.
- **The same participant holds a CRR that gains from the pair.** See below.
- **The balance looks engineered.** Supply and demand matched megawatt for megawatt every
  hour (V622161 is 99.9%, V188821 99.9%) suggests the participant is targeting a net
  position of exactly zero. One reason to do that is cost allocation: CAISO charges part of
  its day-ahead make-whole costs to participants in proportion to their *net* virtual
  demand. A perfectly balanced book pays none of it.
- **A persistent gap.** The price difference between the two locations stays wide despite
  heavy trading against it. Healthy trading closes the gap it profits from.

### What would dismiss it as benign

- **The pair makes a modest, shrinking profit.** That is ordinary arbitrage doing its job.
- **No CRR on the same path**, or a CRR that would *lose* from the pair.
- **The pairs move around.** A participant that shifts between location pairs as prices
  change is chasing mispricing, not maintaining a fixed structure.

### How to test

1. Compute each offsetting participant's profit and loss, leg by leg and for the pair
   together, by month (needs real-time prices: BP-01, BP-04).
2. List the location pairs each participant trades and how stable they are (BP1-01).
3. Join the pairs to CRR holdings at the same two locations (BP-06, BP1-03).
4. Estimate the make-whole charge a balanced book avoids, and compare it with the pair's
   trading profit (BP-08, BP1-04).

### Can this be exploited through CRRs

Yes, in principle, and it is the one documented route. A CRR pays the day-ahead congestion
price difference between a source and a sink. A virtual pair placed at those two locations
changes that difference directly, because virtual bids are cleared in the day-ahead market
like any other bid. A holder can accept a small loss on the virtual pair in exchange for a
larger gain on the CRR. This is exploit `VB-3` in the taxonomy (ETRACOM in CAISO, Louis
Dreyfus in MISO).

Two things limit it. CAISO has a clawback rule, set out below, that reduces a CRR holder's
payment when the same entity's virtual bids materially move a constraint. And the trick
only pays when the CRR position is much larger than the virtual position, which can be
checked. Public data cannot link a virtual participant number to a CRR holder, so the
cases the rule misses can be described but not tested from here.

#### What the clawback rule requires

The rule is CAISO tariff section 11.2.4.6, the "CRR Settlement Rule". It takes money back
only when all four of the following hold. Quotations are from the tariff as of 1 May 2026
unless another source is named.

1. **Same entity.** The rule applies to "a CRR Holder that is also a Convergence Bidding
   Entity". All of one business entity's registrations are added together. Separate
   companies under one parent are not: the market monitor's 2009 design says the rule
   "cannot be applied across different business entities that may be affiliated with the
   same parent corporation". The current tariff says nothing either way on affiliates,
   and we found no later change.
2. **A binding constraint, and a large enough push on it.** For each transmission
   constraint that binds in the day-ahead market or the 15-minute market, in each hour,
   CAISO adds up the effect of the entity's virtual awards on the flow over that
   constraint. That effect "must exceed ... ten (10) percent of the flow limit".
3. **The push helps the holder.** The effect "must be in the direction to increase" the
   value of the holder's CRRs. This is judged against the holder's whole CRR portfolio.
4. **Day-ahead paid more than real time.** Over the peak or off-peak hours of the day,
   the constraint must have contributed more to the CRRs' day-ahead value than it would
   have at 15-minute prices. The amount taken back is that excess, for the hours that
   passed tests 2 and 3.

**The rule is not limited to bids at the CRR's own two locations.** The flow effect in
test 2 is computed "for each Node for which the Convergence Bidding Entity had Virtual
Awards", each weighted by how strongly that location loads the constraint. A bid at a
neighbouring location counts, in proportion to its effect. Hubs and load aggregation
points were exempt until 2017 and are now included. One sentence in CAISO's 2017 filing
says "The CRRs must source or sink at the same location as the virtual award"; it sits in
the discussion of intertie bids and is not in the tariff or the business practice manual.

What the rule does not reach:

- **Anything under ten percent.** An entity whose virtual awards move a constraint by
  9% of its limit is untouched, however large its CRR position. A large CRR position
  makes a small push worthwhile. This follows from the wording; we did not find the
  market monitor naming it as a gap.
- **Affiliates**, as in condition 1: one company holds the CRR, a related company places
  the virtuals.
- **Unrelated parties.** A trader with no CRRs who moves the constraint is outside the
  rule, whoever benefits.
- **Locations with a very weak link to the constraint.** The weights are subject to a
  minimum effectiveness cutoff. We did not verify its size in the tariff text.
- **Each constraint on its own.** The test is per constraint, with no adding across
  constraints. A position spread across many locations can move several constraints by
  less than ten percent each.
- **Past enforcement gaps.** A CAISO bulletin says one class of constraint was not
  evaluated at all from February 2011 to September 2014.

---

## BP2. V172906: the largest price impact from a nearly flat book

### What we saw

Removing V172906 changes the system price in 7,644 of 8,734 hours, by 70 cents on average
(in either direction), the largest effect of any virtual participant. Yet it submits almost
as much demand as supply.

| | Supply | Demand |
|---|---:|---:|
| Submitted, average MW per hour | 457 | 382 |
| Cleared, average MW per hour | 285 | 171 |
| Median bid price relative to the system price | $2.60 below | $0.50 below |
| Middle 80% of bid prices relative to the system price | $27 below to $32 above | $30 below to $31 above |

It bids at about 200 locations an hour (1,994 over the year) in blocks of under 3 MW.

### What it is actually doing

At each location it submits a ladder of prices. Below a centre price it bids to buy; above
that price it offers to sell. In 57% of its location-hours its highest buy price and its
lowest sell price are *exactly the same number*. It is expressing one view per location:
"I think the price here will be X. If the day-ahead price comes in above X, I sell; if
below, I buy."

Three facts follow from that shape:

- **It never trades against itself.** At any clearing price only one side of the ladder
  trades. Its buy and sell bids at the same location both clear in 0.01% of volume.
- **Its submitted book looks balanced, its traded book is not.** 88% offsetting on
  submitted bids, 35% cleared. On average it ends up a net seller of about 113 MW.
- **It is pivotal because its bids are fine-grained and sit at the price.** Many small
  steps straddling the clearing price mean that removing them almost always shifts the
  intersection slightly. It rarely *sets* the price (44 hours), it nudges it.

This is what convergence bidding is designed to be: a participant with a price forecast at
each location pushing the day-ahead price toward it.

### Is anyone else doing this

Not at this scale. The measure is how much of a participant's submitted volume is
two-sided at the same location.

| Participant | Two-sided at the same location | Offsetting, cleared | Hours pivotal | Mean absolute impact |
|---|---:|---:|---:|---:|
| **V172906** | **82%** | 35% | 7,644 | $0.70 |
| V233445 | 35% | 52% | 6,278 | $0.30 |
| V365711 | 29% | 64% | 6,876 | $0.22 |
| V214147 | 19% | 55% | 7,059 | $0.21 |
| V441513 | 19% | 55% | 6,410 | $0.17 |
| V189087 | 19% | 39% | 6,882 | $0.34 |
| V203095 | 18% | 59% | 7,694 | $0.27 |

For everyone else in the market the figure is below 19%, and below 15% for anyone trading meaningful volume.

### What would make it suspicious

- **Consistently right in a way a forecast cannot be.** Very high profit at specific
  locations where one plant's outage or one line's limit decides the price would suggest
  inside knowledge of that plant or line (exploit `VB-5`).
- **Centre prices that lead the market.** Its centre price at a location moves *before*
  public information does.
- **Concentration near assets.** Its largest positions cluster at locations next to
  particular plants, and its direction there flips ahead of those plants' outages.
- **Persistent losses** at locations on a CRR path (the `VB-3` signature again).

### What would dismiss it as benign

- **Ordinary forecasting returns.** A modest average profit, with losses about as often as
  a decent forecast would produce, spread evenly over locations.
- **A broad, even footprint.** Its ten largest locations are 22% of its volume and 17% of
  its volume is at hubs and load aggregation points. That is the footprint of a system-wide
  model, not of an asset owner.
- **No timing advantage** around outage filings.

### How to test

1. Profit and loss by location and month, compared with what a simple public forecast
   would have earned (BP-04, BP2-01).
2. Recover the centre price of each ladder and test whether it predicts the real-time
   price better than the day-ahead price did (BP2-02).
3. Event study around public outage filings at its largest locations (BP2-03).
4. Join its locations to CRR paths (BP-06, BP2-04).

### Can this be exploited through CRRs

Less naturally than BP1. A ladder that buys or sells depending on the price does not hold a
fixed direction at a location, so it cannot be relied on to push a particular constraint a
particular way. It could still be done by skewing the centre price at the two ends of a
path. The test is the same join as BP1, restricted to locations where its position is
persistently one-sided.

### Can the de-anonymisation engine identify it

No, and the reason is structural. The engine identifies *generators* by matching anonymous
bids to public physical records: emissions monitors, capacity ratings, outage tickets,
coordinates. A virtual bid has none of those. And CAISO publishes no convergence-bid data
with a participant name at any level of detail, so there is nothing to match against.

What can be done:

- **Locations resolve.** The sibling project's 2025 crosswalk assigns a real name to most
  of the masked locations. That is how the BP4 locations were identified. It needs a
  correction for the aggregate locations (see BP4 and issue BP-02).
- **"Near a plant" does not apply here.** The idea was that a participant bidding around
  one node might own the plant there. V172906 bids at 1,994 locations with no
  concentration, so there is no plant to be near.
- **The candidate list is closed.** CAISO publishes the names of all registered
  convergence bidding entities. Any participant number is one of those names; public data
  cannot say which.

---

## BP3. V186155: bids mostly supply, yet its presence raises the price

### What we saw

It submits almost three times as much virtual supply as demand. More supply should push
the price down. Yet removing it *lowers* the price by 17 cents on average. It is also the
most frequent price setter in the whole market (856 hours).

### The split that was promised

| | Supply | Demand |
|---|---:|---:|
| Submitted over the year | 7.92 million MWh | 2.81 million MWh |
| Cleared over the year | 0.75 million MWh | 1.40 million MWh |
| Share cleared | 9% | 50% |
| Average cleared MW per hour | 85 | 160 |
| Median bid price relative to the system price | $12.90 above | $2.70 below |

**That resolves the puzzle.** Nine tenths of its supply is priced above the clearing price
and does not trade. What trades is a net purchase of about 75 MW an hour, and a net
purchase raises the price. Across the whole market there is no participant with a net cleared position above
5 MW whose price effect contradicts it, so the leave-one-out results are internally
consistent.

### What it is doing

- **A thin layer everywhere.** About 268 locations an hour, 3,270 over the year, in blocks
  of 3.5 to 4.9 MW. Its ten largest locations are only 6% of its volume. 94% is at
  individual nodes, not hubs.
- **Standing sell offers above the market.** Most of its supply is priced $1 to $23 above
  the system price. Those offers trade only where and when a location's day-ahead price
  jumps, which usually means local congestion. It is a seller of local price spikes.
- **Small purchases near the market.** Its demand bids straddle the price and half of them
  trade, mainly from 7am to 4pm.
- **Fine-grained bids at the margin** are why it sets the price so often.

### The part that is not explained: a change of behaviour from June

| | Jan–May | Jun–Sep | Oct | Nov | Dec |
|---|---:|---:|---:|---:|---:|
| Supply submitted, MW per hour | 65–406 | 845–1,310 | 1,835 | 1,664 | 2,053 |
| Demand submitted, MW per hour | 253–589 | 145–312 | 204 | 339 | 215 |
| Supply cleared, MW per hour | 27–48 | 76–126 | 279 | 152 | 39 |
| Demand cleared, MW per hour | 132–321 | 137–307 | 74 | 47 | 8 |
| Locations used in the month | 366–553 | 413–472 | 1,546 | 2,322 | 1,050 |

In the first half of the year it was mainly a buyer. From June its sell offers grow roughly
tenfold, in October and November it becomes a net seller, and the number of locations it
uses jumps from about 450 to over 2,000. By December almost nothing it submits trades. The
"raises the price" result is a first-half result. Something changed: a strategy, a credit
line, the firm behind the number, or a market rule.

### Is anyone else doing this

Four other participants submit large amounts of supply that almost never trades.

| Participant | Supply submitted, MW per hour | Median price above the system price | Share cleared | Locations per hour |
|---|---:|---:|---:|---:|
| V143600 | 1,524 | $615 | 3.5% | 553 |
| V214147 | 924 | $103 | 6.6% | 106 |
| **V186155** | **906** | **$13** | **9.4%** | **268** |
| V233445 | 526 | $22 | 14.8% | 61 |
| V184269 (active in 911 hours only) | 1,739 while active | $409 | 5.1% | 436 |

V143600 offers 1,500 MW an hour at a median of $615 above the market, across 550
locations, and V184269 offered 1,700 MW an hour at $409 above for about five weeks' worth
of hours. Those are larger and stranger versions of the same thing. V186155 differs from
the others in pricing its offers close enough to the market that they regularly trade and
set the price. V184269 is the only other participant whose submitted direction and traded
direction have opposite signs.

### Trying to identify the participant

It cannot be named from public data, for the reasons given under BP2. What was established:

- **The number is persistent.** V186155 appears in the 2024 file as well, so a multi-year
  history can be built (BP-05).
- **Its footprint does not point to an asset.** 78% of its volume is at locations the
  crosswalk resolves with its highest grade. It is spread thinly over thousands of them.
  The handful of largest ones are small nodes in the northern part of the PG&E area, but at
  6% of volume that is not a signature.
- **No physical counterpart can be linked.** Virtual and physical participant numbers are
  drawn independently; the sibling project measured zero overlap.
- **What would narrow it:** the date of the June change, matched against dated public
  events (new registrations on CAISO's list of convergence bidding entities, credit or
  rule changes). That is circumstantial and should be recorded as such.

### How to investigate further

1. Redo the cleared split against each location's own day-ahead price rather than
   the system price. Its sell offers are designed to trade on local spikes, so the system
   price understates how much of its supply clears (BP-03, BP3-01).
2. Profit and loss by month, split at June (BP-04, BP3-02).
3. Date the change precisely and look for what coincides with it (BP3-03).
4. Check its submitted megawatts against CAISO's published limits on virtual bids at each
   location (BP3-04).
5. Test whether the hours in which it sets the price are hours in which its own position
   benefits from where the price lands (BP3-05).

### Compared with the exploit taxonomy

No entry in `caiso_exploits.tex` matches this pattern.

| Entry | Does it fit | Why |
|---|---|---|
| `VB-1` coupling to physical bids | Cannot be tested | Needs the same entity's physical bids. The taxonomy records that no public link exists. |
| `VB-2` allocation shifting | No | That is a balanced book. This one is 25% offsetting. |
| `VB-3` reinforcing a CRR | Unlikely | Needs a concentrated position at the ends of a path. This is a thin layer over 3,270 locations. |
| `VB-4` manufacturing own commitment | Possible in H1 only | Virtual demand to lift cleared load. But it is spread system-wide, not placed at a unit's node. |
| `VB-5` informed trading | Not indicated | No concentration at any asset. |
| `VB-6` under-collateralised positions | **Closest** | 900 to 2,000 MW an hour of standing offers is a large exposure if prices spike. The taxonomy notes credit is the only standing limit on position size. Not testable: collateral is not public. |

**Suggested additions to the taxonomy:**

- **A screen for out-of-the-money ladders.** Large standing virtual offers far from the
  market (V143600 at $615 above, V214147 at $103 above) are not covered by any entry.
  They trade only in extreme hours. They bear on `VB-6` (tail exposure) and on the
  taxonomy's own finding that submitted bids exceed the published nodal limit in 24% of
  node-hours: these ladders are a candidate explanation for that figure.
- **Aggregate locations can be resolved.** The `VB-3` section says the load aggregation
  points and aggregated hubs cannot be named because they are present in every hour, so
  both ends resolve for only 75 of 54,187 CRR paths. Matching on megawatts instead of on
  presence identifies them with a correlation of 0.995 (see BP4). That would reopen the
  part of the `VB-3` screen that covers 42% of virtual volume.
- **A population figure for `VB-2`.** The taxonomy has no CAISO measurement for balanced
  virtual books. BP1 supplies one: 42 participants above 90% offsetting at location
  prices, carrying 56% of 2025's cleared volume (38 and 54% in 2024; BP1-05).
- **Behavioural breaks as a screen.** A participant whose bidding changes abruptly, like
  V186155 in June, is a cheap event-study anchor that needs no identity.

---

## BP4. The same mirrored position held by many participants

### What we saw, and what the two locations are

Three participants each sell several hundred megawatts of virtual energy at location
878911 and buy a similar amount at location 695510.

The two locations were identified by comparing this project's estimated hourly cleared volume at each
masked location with CAISO's published net cleared virtual volume at every named location:

| Masked location | Real location | Correlation | Runner-up |
|---|---|---:|---:|
| 878911 | PG&E default load aggregation point (`DLAP_PGAE`) | 0.995 | −0.05 |
| 695510 | NP15 generation trading hub, on-peak (`TH_NP15_GEN_ONPEAK`) | 0.995 | 0.38 |

The sibling project's crosswalk lists these two as the San Diego load aggregation point and
the ZP26 hub, graded "ambiguous". Those names are wrong (issue BP-02). The published totals
confirm the picture: over 2025 the PG&E load point cleared 11.4 million MWh of net virtual
supply and the NP15 on-peak hub 11.4 million MWh of net virtual demand.

In plain terms: these participants sell at the price northern California *customers* pay
and buy at the price northern California *generators* receive. The customer price is
normally higher, because delivering power into load centres incurs congestion and losses.
The pair is a bet that this gap is wider in the day-ahead market than it turns out in real
time.

### How many participants do this

| | |
|---|---:|
| Participants holding the pair in at least one hour | 45 |
| Participants holding more than 250,000 MWh of it over the year | 11 |
| Total volume of the pair | 7.9 million MWh |
| Share held by the three originally flagged | 47% |
| Hours in which it is held | 4,709, almost all between 6am and 4pm |
| Average size across all holders when held | 1,681 MW |

| Participant | Pair volume, MWh | Hours held |
|---|---:|---:|
| V158679 | 1,537,535 | 2,184 |
| V146301 | 1,290,125 | 1,750 |
| V622161 | 902,545 | 2,672 |
| V990504 | 676,664 | 2,145 |
| V960606 | 589,901 | 1,906 |
| V188821 | 526,825 | 2,122 |
| V118069 | 484,358 | 3,397 |
| V190212 | 465,587 | 956 |
| V122954 | 303,009 | 1,915 |
| V469913 | 285,744 | 3,767 |
| V329633 | 256,377 | 2,938 |

Each of the two locations is traded by about 100 of the 164 participants, and they are the
two largest virtual locations in the market by volume. The reverse position (buy at the
load point, sell at the hub) is essentially never held: 31,000 MWh against 7.9 million.

So this is not three participants coordinating on an obscure pair of nodes. It is the
single most popular virtual trade in California. That changes the question from "why are
these three doing the same thing" to "why does this gap stay open with 1,700 MW leaning
on it".

### The price gap they are trading

Day-ahead, the PG&E load point price was above the NP15 on-peak hub price in 90% of on-peak
hours, by $2.79 on average: $1.77 from congestion and $1.02 from losses. Weighted by the
pair's volume the gap was $2.49. The pair collects that day-ahead gap and pays back the
real-time gap. Whether it made money depends on real-time prices, which this repository
does not hold.

### Did the same bet keep paying? The 2024 record

Real-time prices for 2025 are not on hand, but the sibling project has a reconciled 2024
profit table by location. It is net over all participants, before any make-whole charges.

| Location, 2024 | Net virtual position | Profit | Per MWh | Months in profit |
|---|---:|---:|---:|---:|
| PG&E load point | 6.9 million MWh net supply | +$15.0 million | $2.18 | 10 of 12 |
| NP15 hub | 8.8 million MWh net demand | +$3.8 million | $0.43 | 6 of 12 |
| All virtual trading, all locations | 42.1 million MWh | +$62.8 million | $1.49 | |

- **The sell leg at the load point paid in 10 of 12 months**, and its volume grew sevenfold
  during the year (110,000 MWh in January, 786,000 in December). Profit per MWh fell from
  $2.53 in the first half to $1.94 in the second but did not disappear.
- **The two legs together earned about $18.9 million, 30% of all virtual profit in
  California that year.**
- **The trade then continued at larger scale** through 2025 (11.4 million MWh at each
  location).

So the day-ahead price at the PG&E load point ran above the real-time price for most of
2024, traders sold into it in growing volume, and the premium shrank only modestly. This is
one location in one year, not yet measured for 2025 or by participant (BP4-01).

### What would make it suspicious

- **A gap that does not close.** 1,700 MW of trading against a $2.79 gap should shrink it.
  If the day-ahead gap stayed consistently wider than the real-time gap all year, the trade
  is collecting a structural payment rather than correcting a mispricing. That would point
  to a flaw in how the two prices are formed, which is a market-design finding even if
  nobody did anything wrong.
- **The same entity profits elsewhere from narrowing the gap.** The pair pushes the
  day-ahead gap *down*. A CRR that runs from the load point back to the hub gains when the
  gap narrows. So does a contract to buy at the load point price and sell at the hub
  price.
- **Tight clustering in timing and size.** V158679 and V146301 hold similar megawatts
  in most months from January to August. If their hourly positions move together more closely than
  the price signal explains, they may be one firm under two registrations. That matters
  because CAISO's clawback rule adds up one entity's registrations but not separate
  affiliates (see "What the clawback rule requires" under BP1).
- **A balanced book to avoid charges**, as in BP1.

### What would dismiss it as benign

- **The gap is real and the trade closes it.** The day-ahead gap exceeds the real-time gap
  by an amount that shrinks as volume rises, and the profit per megawatt is small.
- **Free entry.** 45 participants hold it. A trade that anyone can join and many do is
  hard to describe as a scheme.
- **No CRR benefit.** Holders of CRRs on this path are few and small (below), and the
  common CRR direction on it *loses* from the pair.

### How to test

1. Profit and loss of the pair by month and by participant, and the day-ahead gap minus
   the real-time gap over the year (BP-01, BP4-01).
2. Regress the day-ahead gap on the pair's cleared volume: does more volume shrink it
   (BP4-02).
3. Correlate the hourly positions of the 11 large holders with each other, after removing
   what the price forecast explains (BP4-03).
4. Join to CRR holdings at both locations, in both directions (BP-06, BP4-04).
5. Look for the same structure at the other utility and hub pairs (BP4-05).

### Can this be exploited through CRRs

This is the pattern where the question matters most, and the first look says "probably not
on this path, but check the neighbours".

- **Direction.** Utilities typically hold CRRs *from* the hub *to* their load point, as a
  hedge on delivery cost. Those pay the gap. The virtual pair shrinks the day-ahead gap,
  so it *reduces* what those CRRs pay. The pair hurts the ordinary holder rather than
  helping it. A holder of the opposite right, from the load point to the hub, owes the gap
  and would gain.
- **Scale.** In June 2025, the latest month of CRR data on hand, 10 holders had on-peak
  positions between these two locations totalling about 238 MW, and 7 held about 69 MW
  off-peak. The virtual pair averages 1,681 MW. The CRR exploit only pays when the CRR
  position is much *larger* than the virtual one. Here it is seven times smaller.
- **What is not covered.** CRRs that start or end at one of these two locations and go
  somewhere else are also affected by the pair. And the CRR data stops at June 2025.

The cost to customers is a separate question from any exploit. If utilities' hedges pay
less because virtual trading narrows the day-ahead gap, while the virtual traders collect
the gap, that is a transfer worth measuring whoever is behind it.
