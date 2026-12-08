/**
 * Merit-order clearing engine — a direct port of `src/engine/clearing.py`.
 *
 * The static build has no Python backend, so the solver runs here instead. This is a
 * port rather than a reimplementation: the same block semantics, the same price grid,
 * the same tie-breaking, the same derate. It is verified against the Python engine on
 * exported hours, so the browser and the server agree to the cent.
 */

export const BID_FLOOR = -150;
export const BID_CAP = 1000;

/**
 * What the availability derate scales. The physical story behind the derate does not
 * apply to a financial (virtual) bid, so this is a modelling choice — and the sign of
 * the with/without-virtuals result depends on it. Must match clearing.py exactly.
 *
 *   all_supply     δ·(phys supply + virt supply) = demand            (original)
 *   physical_only  δ·phys supply + virt supply = demand              (default)
 *   symmetric      δ·(phys supply + virt supply) = phys demand + δ·virt demand
 */
export const DERATE_MODES = ['all_supply', 'physical_only', 'symmetric'] as const;
export type DerateMode = (typeof DERATE_MODES)[number];
export const DEFAULT_DERATE_MODE: DerateMode = 'physical_only';
export const LEGACY_DERATE_MODE: DerateMode = 'all_supply';

/** Columnar side of the stack: price, MW, owner index — parallel arrays. */
export interface Side { p: number[]; m: number[]; o: number[] }

export interface Stack {
  supply: Side;
  demand: Side;
  owners: string[];
  ownerType: string[];
  ownerVirtual: boolean[];
}

export interface Clearing {
  price: number;
  quantity: number;
  supplyAtPrice: number;
  demandAtPrice: number;
  binding: 'intersect' | 'supply_short' | 'demand_short' | 'empty';
  marginalSide: 'supply' | 'demand' | 'none';
  marginal: { owner: string; resType: string; mw: number }[];
}

export interface Scenario {
  removeVirtuals: boolean;
  removeOwners: string[];
  supplyPriceShift: number;
  demandPriceShift: number;
  supplyMwScale: number;
  demandMwScale: number;
}

export const emptyScenario: Scenario = {
  removeVirtuals: false, removeOwners: [], supplyPriceShift: 0,
  demandPriceShift: 0, supplyMwScale: 1, demandMwScale: 1,
};

function applySide(s: Side, stack: Stack, sc: Scenario, priceShift: number,
                   mwScale: number): Side {
  const drop = new Set(sc.removeOwners);
  const p: number[] = [], m: number[] = [], o: number[] = [];
  for (let i = 0; i < s.p.length; i++) {
    const oi = s.o[i];
    if (sc.removeVirtuals && stack.ownerVirtual[oi]) continue;
    if (drop.size && drop.has(stack.owners[oi])) continue;
    p.push(s.p[i] + priceShift);
    m.push(s.m[i] * mwScale);
    o.push(oi);
  }
  return { p, m, o };
}

export function applyScenario(stack: Stack, sc: Scenario): Stack {
  return {
    ...stack,
    supply: applySide(stack.supply, stack, sc, sc.supplyPriceShift, sc.supplyMwScale),
    demand: applySide(stack.demand, stack, sc, sc.demandPriceShift, sc.demandMwScale),
  };
}

/** Cumulative MW offered at or below each grid price. */
function supplyCurve(s: Side, grid: number[]): number[] {
  const idx = s.p.map((_, i) => i).sort((a, b) => s.p[a] - s.p[b]);
  const sp = idx.map((i) => s.p[i]);
  const cum: number[] = [];
  let run = 0;
  for (const i of idx) { run += s.m[i]; cum.push(run); }
  const out: number[] = [];
  let j = 0;
  for (const g of grid) {
    while (j < sp.length && sp[j] <= g + 1e-9) j++;
    out.push(j === 0 ? 0 : cum[j - 1]);
  }
  return out;
}

/** Cumulative MW bid at or above each grid price. */
function demandCurve(d: Side, grid: number[]): number[] {
  const idx = d.p.map((_, i) => i).sort((a, b) => d.p[a] - d.p[b]);
  const dp = idx.map((i) => d.p[i]);
  const revCum: number[] = new Array(idx.length);
  let run = 0;
  for (let k = idx.length - 1; k >= 0; k--) { run += d.m[idx[k]]; revCum[k] = run; }
  const out: number[] = [];
  for (const g of grid) {
    // first index whose price >= g
    let lo = 0, hi = dp.length;
    while (lo < hi) { const mid = (lo + hi) >> 1; if (dp[mid] < g - 1e-9) lo = mid + 1; else hi = mid; }
    out.push(lo < dp.length ? revCum[lo] : 0);
  }
  return out;
}

function marginalAt(stack: Stack, price: number): Pick<Clearing, 'marginalSide' | 'marginal'> {
  for (const [side, s] of [['supply', stack.supply], ['demand', stack.demand]] as const) {
    const agg = new Map<number, number>();
    for (let i = 0; i < s.p.length; i++) {
      if (Math.abs(s.p[i] - price) <= 1e-6) agg.set(s.o[i], (agg.get(s.o[i]) ?? 0) + s.m[i]);
    }
    if (agg.size) {
      return {
        marginalSide: side,
        marginal: [...agg.entries()]
          .sort((a, b) => b[1] - a[1])
          .map(([oi, mw]) => ({ owner: stack.owners[oi], resType: stack.ownerType[oi], mw })),
      };
    }
  }
  return { marginalSide: 'none', marginal: [] };
}

/** One side split into its physical and virtual blocks. */
function split(s: Side, stack: Stack): { phys: Side; virt: Side } {
  const phys: Side = { p: [], m: [], o: [] }, virt: Side = { p: [], m: [], o: [] };
  for (let i = 0; i < s.p.length; i++) {
    const t = stack.ownerVirtual[s.o[i]] ? virt : phys;
    t.p.push(s.p[i]); t.m.push(s.m[i]); t.o.push(s.o[i]);
  }
  return { phys, virt };
}

const total = (s: Side) => s.m.reduce((a, b) => a + b, 0);

/** MW at or beyond a price, split physical / virtual (supply <= p, demand >= p). */
export function inTheMoney(stack: Stack, pStar: number) {
  const q = { supply: 0, demand: 0, physSupply: 0, virtSupply: 0, physDemand: 0, virtDemand: 0 };
  const s = stack.supply, d = stack.demand;
  for (let i = 0; i < s.p.length; i++) {
    if (s.p[i] > pStar) continue;
    q.supply += s.m[i];
    if (stack.ownerVirtual[s.o[i]]) q.virtSupply += s.m[i]; else q.physSupply += s.m[i];
  }
  for (let i = 0; i < d.p.length; i++) {
    if (d.p[i] < pStar) continue;
    q.demand += d.m[i];
    if (stack.ownerVirtual[d.o[i]]) q.virtDemand += d.m[i]; else q.physDemand += d.m[i];
  }
  return q;
}

/**
 * The derate implied by the realised price, for one mode — port of `fit_delta`.
 * NaN when the denominator is not positive or the result is negative or non-finite.
 */
export function fitDelta(stack: Stack, pStar: number, mode: DerateMode): number {
  const q = inTheMoney(stack, pStar);
  let num: number, den: number;
  if (mode === 'all_supply') { num = q.demand; den = q.supply; }
  else if (mode === 'physical_only') { num = q.demand - q.virtSupply; den = q.physSupply; }
  else { num = q.physDemand; den = q.supply - q.virtDemand; }
  if (!(den > 0)) return NaN;
  const d = num / den;
  return Number.isFinite(d) && d >= 0 ? d : NaN;
}

/** The stack as the engine sees it — block MW pre-scaled by the derate. For plotting. */
export function effectiveStack(stack: Stack, delta: number, mode: DerateMode): Stack {
  const scale = (s: Side, which: 'all' | 'phys' | 'virt' | 'none'): Side => ({
    p: s.p, o: s.o,
    m: s.m.map((v, i) => {
      const isV = stack.ownerVirtual[s.o[i]];
      const hit = which === 'all' || (which === 'phys' && !isV) || (which === 'virt' && isV);
      return hit ? v * delta : v;
    }),
  });
  return {
    ...stack,
    supply: scale(stack.supply, mode === 'physical_only' ? 'phys' : 'all'),
    demand: scale(stack.demand, mode === 'symmetric' ? 'virt' : 'none'),
  };
}

export function clear(stack: Stack, delta = 1, mode: DerateMode = DEFAULT_DERATE_MODE): Clearing {
  const s = stack.supply, d = stack.demand;
  const none = { marginalSide: 'none' as const, marginal: [] };
  const totalSupply = s.m.reduce((a, b) => a + b, 0);
  const totalDemand = d.m.reduce((a, b) => a + b, 0);
  if (!s.p.length || !d.p.length) {
    return { price: NaN, quantity: 0, supplyAtPrice: totalSupply,
             demandAtPrice: totalDemand, binding: 'empty', ...none };
  }

  const grid = [...new Set([...s.p, ...d.p])].sort((a, b) => a - b);
  // The legacy branch keeps the original order of operations (one cumulative sum
  // over the whole side, then one multiply) so `all_supply` is unchanged.
  let sup: number[], dem: number[], effectiveSupply: number;
  if (mode === 'all_supply') {
    sup = supplyCurve(s, grid).map((v) => v * delta);
    dem = demandCurve(d, grid);
    effectiveSupply = totalSupply * delta;
  } else if (mode === 'physical_only') {
    const { phys, virt } = split(s, stack);
    const sv = supplyCurve(virt, grid);
    sup = supplyCurve(phys, grid).map((v, i) => v * delta + sv[i]);
    dem = demandCurve(d, grid);
    effectiveSupply = total(phys) * delta + total(virt);
  } else {
    const { phys, virt } = split(d, stack);
    const dv = demandCurve(virt, grid);
    sup = supplyCurve(s, grid).map((v) => v * delta);
    dem = demandCurve(phys, grid).map((v, i) => v + dv[i] * delta);
    effectiveSupply = totalSupply * delta;
  }

  // `delta` is fitted so that scaled supply equals scaled demand EXACTLY at the
  // realised price, in every mode, so the feasibility test is an exact tie there and
  // the outcome would otherwise depend on floating-point summation order. Must match
  // clearing.py exactly.
  let k = -1;
  for (let i = 0; i < grid.length; i++) {
    const tol = 1e-6 + Math.abs(dem[i]) * 1e-9;
    if (sup[i] >= dem[i] - tol) { k = i; break; }
  }
  if (k < 0) {
    return { price: BID_CAP, quantity: effectiveSupply,
             supplyAtPrice: sup[sup.length - 1], demandAtPrice: dem[dem.length - 1],
             binding: 'supply_short', ...none };
  }
  if (k === 0 && dem[0] <= 0) {
    return { price: BID_FLOOR, quantity: 0, supplyAtPrice: sup[0], demandAtPrice: dem[0],
             binding: 'demand_short', ...none };
  }
  const price = grid[k];
  return {
    price,
    quantity: dem[k] > 0 ? Math.min(sup[k], dem[k]) : sup[k],
    supplyAtPrice: sup[k], demandAtPrice: dem[k],
    binding: 'intersect',
    ...marginalAt(stack, price),
  };
}

/** Aggregate curve sampled for plotting, matching the API's `curve_points`. */
export function curvePoints(s: Side, ascending: boolean, n = 240) {
  if (!s.p.length) return [];
  const idx = s.p.map((_, i) => i).sort((a, b) => (ascending ? s.p[a] - s.p[b] : s.p[b] - s.p[a]));
  let run = 0;
  const pts = idx.map((i) => { run += s.m[i]; return { price: s.p[i], mw: run }; });
  const step = Math.max(1, Math.floor(pts.length / n));
  const out = pts.filter((_, i) => i % step === 0);
  if (out[out.length - 1] !== pts[pts.length - 1]) out.push(pts[pts.length - 1]);
  return out;
}
