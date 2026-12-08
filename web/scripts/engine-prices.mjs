// Runs the browser clearing engine over exported hour files and prints its prices as
// JSON, for `src/verify_engine_port.py` to compare against the Python engine.
//
//   node engine-prices.mjs <compiled engine.js> <hours dir>
//
// Not part of the app. Scenarios must stay in step with SCENARIOS in the Python script.
import { readdirSync, readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const [enginePath, hoursDir] = process.argv.slice(2);
const eng = await import(pathToFileURL(resolve(enginePath)).href);

const out = {};
for (const f of readdirSync(hoursDir).filter((n) => n.endsWith('.json')).sort()) {
  const h = JSON.parse(readFileSync(join(hoursDir, f), 'utf8'));
  if (h.actual_mce === null) continue;
  const stack = { supply: h.supply, demand: h.demand, owners: h.owners,
                  ownerType: h.owner_type, ownerVirtual: h.owner_virtual };

  // the three largest owners by total MW, ties broken by name - same rule as Python
  const mwByOwner = new Array(h.owners.length).fill(0);
  for (const side of [h.supply, h.demand]) side.o.forEach((o, i) => { mwByOwner[o] += side.m[i]; });
  const top = h.owners.map((name, i) => ({ name, mw: mwByOwner[i] }))
    .sort((a, b) => b.mw - a.mw || (a.name < b.name ? -1 : 1)).slice(0, 3).map((o) => o.name);

  const scenarios = {
    base: {},
    no_virtuals: { removeVirtuals: true },
    supply_shift: { supplyPriceShift: 5 },
    supply_scale: { supplyMwScale: 0.9 },
    demand_scale: { demandMwScale: 1.1 },
    ...Object.fromEntries(top.map((o, i) => [`drop_top${i + 1}`, { removeOwners: [o] }])),
  };

  const rec = {};
  for (const mode of eng.DERATE_MODES) {
    // same rule as staticSource.hourDelta
    const fitted = eng.fitDelta(stack, h.actual_mce, mode);
    const delta = h.deltas ? (h.deltas[mode] ?? NaN) : (mode === 'all_supply' ? h.delta : fitted);
    const prices = {};
    if (Number.isFinite(delta)) {
      for (const [name, sc] of Object.entries(scenarios)) {
        const r = eng.clear(eng.applyScenario(stack, { ...eng.emptyScenario, ...sc }), delta, mode);
        prices[name] = { price: r.price, binding: r.binding };
      }
    }
    rec[mode] = { delta: Number.isFinite(delta) ? delta : null,
                  fitted: Number.isFinite(fitted) ? fitted : null, prices };
  }
  out[h.ts] = rec;
}
process.stdout.write(JSON.stringify(out));
