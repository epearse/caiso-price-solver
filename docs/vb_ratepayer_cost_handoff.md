# Handoff: does virtual bidding cost ratepayers money once you count who funds the traders?

*Handoff for a Claude Code session on the CAISOPEIA repo. Written 2026-12-01 for Erin Pearse.
Read this top to bottom before touching data. Companion background:
`claude/virtual_bidding_evidence_base.md` (DMM record and literature),
`claude/virtual_bid_counterfactual_feasibility.md` (Tier A/B designs),
`claude/da_rt_convergence_structural_barriers.md` (why the DA–RT gap persists),
`03_data_contracts.md` (parquet schemas and directory conventions).*

## 1. The question and the hypothesis

The received view is that virtual bidding lowers day-ahead prices and that the profits traders earn
are a transfer, not a cost. Both halves are only half right for California ratepayers.

Trader profit on cleared virtual supply equals the day-ahead premium on the megawatts it displaced:
the displaced seller would have been paid the day-ahead price and instead the energy is sold in
real time at the lower 15-minute price. At a single price, the settlement identity is

> (what load pays) − (what physical generators receive) = net virtual profit,

and in a world where the virtual bid does not move the price, load pays the same with or without
the trade, so the profit comes out of the *sellers'* pockets. The hypothesis is that in CAISO those
sellers are, to a large degree, ratepayers: utility-owned plants, tolling agreements where the
IOU keeps the market revenue, and PPAs where the LSE is the scheduling coordinator all pass energy
market revenue through to retail customers (for the IOUs, via the ERRA balancing accounts). To the
extent the counterparties are ratepayer-backed, the $50–60M/yr DMM reports as convergence bidding
profit is a ratepayer cost. Meanwhile, the "benefit" side is overstated for hedged LSEs: a lower
day-ahead price cuts their purchase cost *and* their resale revenue on contracted generation, so
only the LSE's hourly net position matters.

**Hypothesis (H1).** Trader profits funded by ratepayer-backed generation, plus induced uplift,
exceed the ratepayer share of the price and production-cost benefits of virtual bidding in CAISO
in 2024.

**What H1 is not.** It is not a claim that virtual bidding fails to converge prices, nor that it
raises the LMP. It is a claim about the ratepayer ledger. Keep those separate in every output.

## 2. The ledger to fill in

For 2024 (and 2025 if data allow), produce this table with a point estimate and a defensible
lower/upper bound for each line, in $M/yr:

| Line | Sign for ratepayers | How it is estimated |
|---|---|---|
| L1. Trader profit funded by ratepayer-backed generation | cost | §4, steps 1–2 |
| L2. Trader profit funded by merchant/out-of-state generation | neutral (transfer from investors) | §4, step 2 |
| L3. Price effect × LSE net day-ahead position | benefit if net short, cost if net long, by hour | §4, step 3 |
| L4. Induced RUC/BCR uplift net of the amount charged back to virtual bids | cost | §4, step 4 |
| L5. Production-cost (fuel) savings | benefit | cite Jha & Wolak (2023): ~$16.6M/yr; do not re-estimate here |
| **Net** | | L3 + L5 − L1 − L4 |

L1 + L2 must reconcile to DMM's published totals (2024: virtual supply +$72.9M, virtual demand
−$10.1M, BCR charged to virtuals $12M, net $50.8M). If the replication is off by more than ~10%,
stop and find out why before attributing anything.

## 3. Data

**Already in `data/processed/` (per `03_data_contracts.md`, confirm they exist and cover all of
2024):** `dam_lmp_2024.parquet` (hourly DA LMP by node), `rtm_lmp_2024.parquet` (15-minute LMP
by node), `system_load_2024.parquet`, `outages_2024.parquet`, `plant_reference.parquet`,
`caiso_eia_matches.parquet`, `plant_node_map.parquet` (if GEO-* is done), and `bids_dam.parquet`
if the sourcing decision was resolved — check the gating block in `03_data_contracts.md` first.

**To pull from OASIS (network is not available inside the Claude Code sandbox; use the existing
month-by-month puller from Erin's machine or TIDE, then drop parquet into `data/processed/`):**

- `ENE_CB_CLR_AWARDS` — cleared virtual MW by node and hour, split supply/demand. This is the
  treatment series and the basis for L1/L2.
- `ENE_CB_AWARDS` and `ENE_CB_MKT_SUM` — hourly and daily aggregates, for reconciliation to DMM.
- `CB_NODAL_LIMITS` — to flag hours/nodes where the limit binds (used in the suspicion check, §6).
- RUC procurement MW by hour. **Verify the report name against the OASIS interface specification
  before coding; do not guess it.** If no public hourly RUC series exists, fall back to DMM's
  monthly figures.

**Ownership and contract status (for L1/L2):** EIA-860 owner/operator fields (already in
`plant_reference.parquet` as `utility_name`, which misses shared parentage — extend with the
EIA-860 ownership file), the CPUC RPS contract database and IOU resource lists, the CEC QFER
owner field, and FERC EQR (issue DA-04, branch `origin/erin/DA-04/FERC-EQR`, never merged — treat
as an optional enrichment, not a dependency). Produce `plant_ratepayer_backing.parquet`:

| column | type | notes |
|---|---|---|
| plant_id | int | → plant_reference |
| backing_class | str | `iou_owned` / `iou_tolled_or_ppa` / `cca_ppa` / `merchant` / `import_or_unknown` |
| backing_share | float | 0–1, share of revenue that flows to a CA LSE; 1.0 for owned/tolled, contract-dependent for PPA, 0 for merchant |
| source | str | which dataset established it |
| confidence | str | confirmed / likely / assumed |

**LSE net position (for L3):** CAISO does not publish per-LSE day-ahead positions. Build an
approximation per IOU and hour: DLAP load (PGAE, SCE, SDGE; from OASIS load reports) minus
generation attributable to that IOU's portfolio (owned + tolled + PPA plants from the backing
table, hourly output from CEMS for thermal and from CAISO renewables reports otherwise). Record
it as `lse_net_position_2024.parquet` with the attribution method in a column, and say in the
report that it is an approximation.

## 4. Steps, in order

**Step 0 — reconcile the bid-book status.** `03_data_contracts.md` says the DAM bid sourcing
decision is unfilled; the site guide says a full 2024 bid book exists. Settle which is true and
record it in the gating block. Steps 1–2a do not need the bid book; step 2b does.

**Step 1 — replicate DMM's virtual profit series.** For every node and hour with a cleared
virtual award, profit = MW × (LMP_DA − mean of the four 15-minute LMPs). Settle against the
15-minute price, never the 5-minute price; DMM's own wording is "converge day-ahead and 15-minute
prices." Sum by direction and month, and compare with DMM's 2024 annual and quarterly figures.
Save `vb_profit_2024.parquet` (node, hour, direction, mw, da_lmp, fmm_lmp_mean, profit). Report
the reconciliation gap before going further.

**Step 2a — first-cut counterparty attribution (no bid book needed).** For each node-hour of
cleared virtual supply, attribute the profit to physical generation at or near that node using
`plant_node_map.parquet`, weighted by each plant's share of day-ahead cleared MW there (or
nameplate if DA awards by plant are unavailable). Join `plant_ratepayer_backing.parquet` and sum
profit × backing_share into L1 and the remainder into L2. Do the same for virtual demand with
the sign reversed. This is coarse and it says so; its purpose is a bounded estimate.

**Step 2b — structural attribution (needs the bid book and the identity layer).** Run the Tier A
re-clearing from the feasibility memo: rebuild each hour's supply and demand curves with and
without the virtual segments and record which physical segments change status. The displaced
segments' seq_ids go through `identity.parquet` to plants, then to the backing table. This gives
the counterparties directly rather than by proximity. Where 2a and 2b disagree by more than the
width of the 2a bounds, 2b wins and the disagreement is reported.

**Step 3 — price effect weighted by net position.** From the Tier A re-clearing, take the hourly
day-ahead price change attributable to virtual bids (system marginal energy cost; nodal if the
run supports it). Multiply by the IOU hourly net position from §3. Sum by hour of day and month
so the midday (net long, lower price hurts) and evening (net short, lower price helps) halves are
visible separately before they are netted.

**Step 4 — uplift.** Regress hourly RUC procurement MW on cleared net virtual supply with
hour-of-day, month, load forecast, and outage MW controls; DMM says this correlation exists, so a
null is a pipeline red flag, not a finding. Convert induced RUC MW to dollars using DMM's reported
RUC BCR totals, subtract the $12M (2024) charged back to virtual bids, and report L4 with the
regression's confidence interval.

**Step 5 — assemble.** Fill the §2 table. State explicitly which lines are point estimates and
which are bounds, and give the net under the most favorable and least favorable attribution.

## 5. Falsification and sanity checks (run these; put the results in the report)

- Direction check: confirm day-ahead exceeded the 15-minute price on average at eligible nodes in
  2024, so that virtual supply is the profitable side. If a month flips sign, the attribution
  logic flips with it; handle that month separately.
- Placebo: repeat step 2a with next-day cleared virtual awards. Attribution that looks the same is
  measuring node composition, not displacement.
- Hedged-LSE check: compute L3 twice, once with the net position and once naively with gross load.
  The ratio is the overstatement in the usual "virtual bidding lowered prices by $X" claim.
- Ineligible-node control: day-ahead minus 15-minute spreads at intertie scheduling points have no
  virtual arbitrage. Their spread is the no-arbitrage baseline for the eligible-node spread.
- Noise: block-bootstrap by day for every annual mean; a one-year mean gap carries roughly
  $1–3/MWh of uncertainty.

## 6. Standing suspicion rule, applied here

Per the project's rule, do not clear any pattern as benign because it is common. Two things to
flag rather than resolve: nodes where cleared virtual supply is persistently profitable *and*
`CB_NODAL_LIMITS` is not binding (a trader with room to arbitrage more who does not), and plants
whose own node shows systematic virtual demand losses alongside physical day-ahead sales at
elevated prices (the own-plant pairing from Kohansal et al.; DMM reports physical generators lost
money on virtual positions in aggregate in 2024, which exonerates nothing). Log both as
candidate events for the detector, not as findings of this analysis.

## 7. Deliverables and conventions

- Parquet artifacts with the schemas above, under `data/processed/`, versioned per the contract
  rule; a short schema note added to `03_data_contracts.md`.
- A Markdown report, `docs/vb_ratepayer_ledger_2024.md`, written for RAs: the §2 table, the
  reconciliation to DMM, the hour-of-day split for L3, the falsification results, and a plain
  statement of what was assumed. American spelling; plain section titles.
- Scripts in the repo's existing layout; polars or duckdb; no notebooks as the deliverable.
- Issue tracking: when a step is done, draft the copy-paste synopsis Erin uses (what was done,
  deliverable + filename, location, role, decisions/lessons). **Issue labels: this handoff proposes
  the prefix `VB-` (VB-0 through VB-5 matching §4) — that prefix is new and must be confirmed by
  Erin before it is used anywhere; do not invent other labels.**
- Flag every unverified assumption in the report with the word "assumed" so they can be found.

## 8. Known traps

- The 15-minute price, not the 5-minute price, is what virtual bids settle against. The
  15-minute–5-minute gap is operator-made and off limits to arbitrage.
- Virtual bids are not allowed at interties (since 2011) or at PacifiCorp nodes (EDAM, since
  May 2026); 2024 data are CAISO-only, so this affects only the control in §5.
- Do not use net virtual position; keep supply and demand separate throughout. They have opposite
  mechanical signs and are placed on different information.
- `utility_name` in `plant_reference.parquet` is the operator string and misses parent companies
  and contract status; it is not a backing classification.
- The DA premium that virtual supply captures is the same premium LSEs used to capture by
  under-scheduling load before 2011 (Jha & Wolak). That is context for the write-up, not a line
  in the ledger.
- Whether PUB_BID flags ISO-generated bids, and whether it carries virtual bids as their own
  resource type, are both unverified; check against a downloaded day before relying on either.
