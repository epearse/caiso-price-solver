# Every location pair in the 2025 virtual book (BP-09)

CAISO day-ahead market, calendar 2025. Follow-up item BP-09 of the bidder-pattern
write-up (`docs/bidder_patterns.md` and `docs/bidder_pattern_issues.md`, in PR #21).
Tracked in caisopeia #1878.

> **Identification policy (BP-07, decided by the PI 2026-12-09).** Only trading hubs
> and load aggregation points may be named, and only with the measurement behind the
> name. This document names the two that BP4 identified. Every other location is a
> masked number, and no participant is named.


BP4 was found by accident. To find the rest, `src/analysis/location_pairs.py` splits
every participant's offsetting volume into location pairs, hour by hour, for the
whole of 2025. "Cleared" here is the same estimate as in the bidder-pattern write-up: judged
against the hourly system energy price, not the price at each location (BP-03
replaces it).

**How a pair is counted.** Within one participant and one hour, a location's supply
and demand first cancel each other (a *self pair*). What remains is a set of net
sell locations and net buy locations. Only the matched part (the smaller of total
net supply and total net demand) is shared out across them, in proportion to the
size of each leg. Pair volumes therefore add up exactly to the offsetting volume
behind the offsetting share in BP1. The difference is 7e-9 MWh on 38.9 million.
With several legs on each side, which sale "goes with" which purchase is not
observable, so the split is a convention. The table also carries `mwh_min`, the sum
of the smaller leg for each pair, which uses no split. It is an upper bound, because
it counts a leg once for every pair it appears in. Pairs have a direction: selling
at A and buying at B is a different trade from the reverse, which is reported
beside it.

| | |
|---|---:|
| Cleared virtual volume, both sides | 102.4 million MWh |
| Offset by the same participant in the same hour | 38.9 million MWh (75.9% of gross) |
| Of that, at the same location | 0.7% |
| Participants with any offsetting volume | 137 |
| Ordered location pairs with any volume | 6.84 million |
| Pairs that carry half of the offsetting volume | 529 |
| Pairs that carry 90% of it | 217,054 |
| Pairs held by 10 or more participants | 13,609 |
| Pairs above 100,000 MWh | 12 |

The long tail comes from participants that spread small amounts over hundreds of
locations every hour (BP2's ladder is one). The concentrated head is the part that
matters.

**The largest pairs.** Locations stay masked numbers except the two that BP4
identified. Every location in the top ten is an aggregate pricing point (CAISO's
`AP Node` type) except 647335, an ordinary node.

| Rank | Sell at | Buy at | Allocated MWh | Holders | Effective holders | Largest holder's share | Hours | Reverse MWh |
|---:|---|---|---:|---:|---:|---:|---:|---:|
| 1 | PG&E load point (878911) | NP15 on-peak hub (695510) | 7,274,161 | 47 | 9.6 | 20% | 4,738 | 5,364 |
| 2 | PG&E load point (878911) | 186976 | 1,563,115 | 44 | 9.8 | 17% | 3,429 | 1,467 |
| 3 | 575611 | NP15 on-peak hub (695510) | 837,542 | 76 | 14.2 | 13% | 4,822 | 83,698 |
| 4 | 266327 | 186976 | 237,930 | 64 | 9.1 | 20% | 3,397 | 34,136 |
| 5 | PG&E load point (878911) | 186426 | 208,481 | 38 | 3.8 | 48% | 3,972 | 40,352 |
| 6 | 715108 | NP15 on-peak hub (695510) | 205,461 | 32 | 7.5 | 25% | 4,786 | 14,680 |
| 7 | PG&E load point (878911) | 715108 | 170,992 | 49 | 7.4 | 24% | 7,618 | 67,991 |
| 8 | 186426 | NP15 on-peak hub (695510) | 162,905 | 56 | 9.8 | 20% | 4,649 | 12,031 |
| 9 | 647335 | NP15 on-peak hub (695510) | 158,484 | 24 | 2.1 | 66% | 4,867 | 276 |
| 10 | 157703 | NP15 on-peak hub (695510) | 149,509 | 38 | 7.6 | 24% | 4,662 | 76 |

"Effective holders" is one over the Herfindahl index of holders' volume shares: the
number of equal-sized holders that would give the same concentration.

What this adds to BP4:

- **The BP4 pair is the largest by a factor of almost five, but it is not alone.**
  It carries 18.7% of all offsetting volume. The PG&E load point is the sell leg of
  eight of the top fifteen pairs, and the NP15 on-peak hub is the buy leg of six of
  the top ten. The structure is "sell the northern load point, buy the northern
  generation hub, and variations on it", not a single pair.
- **Pair 2 is the next one to identify.** 1.56 million MWh, 44 holders, the same
  sell leg as BP4 and an aggregate buy leg (186976, traded by 100 participants).
  Naming it is BP-02's job (caisopeia #1876, #1877). Under the BP-07 policy it may
  be named once that is done, because it is an aggregate location.
- **Pair 9 is the one concentrated pair near the top.** One holder carries 66% of its
  volume (2.1 effective holders), and its sell leg is an ordinary node, which stays
  masked under the policy. It is the first candidate from this table for the
  single-participant questions in BP1 (CRRs on the same path, BP-06).
- **The two largest pairs run one way; some others do not.** The reverse of pairs 1, 2,
  9 and 10 is under 0.2% of their volume. Pairs 3 to 8 have a reverse of 7% to 40%
  (pair 7: 40%), so for them the direction changes with the hour or the holder.
  `reverse_mwh` is in the table for every pair.

**Cross-check against BP4's figures.** BP4 reported 45 holders, 4,709 hours and 7.9
million MWh for its pair. This table gives 47 holders, 4,738 hours, 7.27 million MWh
allocated and 8.50 million on the unallocated bound. BP4's figure was computed ad hoc
and its definition is not recorded. It falls between the two measures, which is
where a definition that takes the smaller leg without sharing legs across pairs
would land.

Outputs (in `data/derived/`, gitignored):
`location_pairs_2025_cleared.parquet` has one row per ordered pair, with its ranks;
`location_pairs_2025_cleared_holders.parquet` has one row per pair, participant and
month, which is the input for BP1-01;
`location_pairs_2025_cleared.json` holds the totals and the top 25.
`--basis submitted` builds the same tables from all submitted MW.
