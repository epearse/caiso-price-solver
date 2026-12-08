"""Check the TypeScript engine against the Python engine on every exported hour.

The static site clears the market in the browser with `web/src/lib/engine.ts`, a port
of `engine/clearing.py`. A port that is merely assumed equivalent ships silent
disagreements: every one found so far produced plausible-but-different prices. So for
every hour in the bundle, every derate mode, and a set of scenario edits, both engines
are run and their clearing prices must be identical - not close, identical, since both
clear at a submitted bid price. The per-mode derate fit is compared too.

Run this before publishing a re-exported bundle:

    python src/verify_engine_port.py

Needs Node and the web dependencies (`cd web && npm ci`) for the TypeScript compiler.
Reads only `web/public/data/hours/`.
"""
from __future__ import annotations

import glob
import json
import subprocess
import tempfile

import numpy as np

import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from engine.clearing import DERATE_MODES, Stack, clear, fit_delta
from analysis.derate_sample import BUNDLE, ROOT, hour_delta, stack_from_hour_file

WEB = ROOT / "web"


def scenarios(st: Stack) -> dict:
    """Scenario edits, mirrored in web/scripts/engine-prices.mjs."""
    owners = np.concatenate([st.supply_owner, st.demand_owner])
    mw = np.concatenate([st.supply_mw, st.demand_mw])
    tot = {}
    for o, m in zip(owners, mw):
        tot[o] = tot.get(o, 0.0) + m
    top = [o for o, _ in sorted(tot.items(), key=lambda r: (-r[1], r[0]))[:3]]

    def edit(s: Stack, supply_shift=0.0, supply_scale=1.0, demand_scale=1.0) -> Stack:
        return Stack(s.supply_mw * supply_scale, s.supply_price + supply_shift,
                     s.demand_mw * demand_scale, s.demand_price,
                     s.supply_owner, s.demand_owner, s.supply_virtual, s.demand_virtual,
                     s.supply_type, s.demand_type)

    out = dict(
        base=st,
        no_virtuals=st.without_virtuals(),
        supply_shift=edit(st, supply_shift=5.0),
        supply_scale=edit(st, supply_scale=0.9),
        demand_scale=edit(st, demand_scale=1.1),
    )
    for i, o in enumerate(top):
        out[f"drop_top{i + 1}"] = st.without_owner(o)
    return out


def python_prices(bundle: pathlib.Path) -> dict:
    out = {}
    for f in sorted(glob.glob(str(bundle / "hours" / "*.json"))):
        h = json.load(open(f))
        if h.get("actual_mce") is None:
            continue
        st = stack_from_hour_file(h)
        scen = scenarios(st)
        rec = {}
        for mode in DERATE_MODES:
            d = hour_delta(h, st, mode)
            fitted = fit_delta(st, float(h["actual_mce"]), mode)
            prices = {}
            if np.isfinite(d):
                for name, s in scen.items():
                    r = clear(s, d, mode)
                    prices[name] = dict(price=r.price, binding=r.binding)
            rec[mode] = dict(delta=d if np.isfinite(d) else None,
                             fitted=fitted if np.isfinite(fitted) else None, prices=prices)
        out[h["ts"]] = rec
    return out


def typescript_prices(bundle: pathlib.Path) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        tsc = WEB / "node_modules" / ".bin" / "tsc"
        if not tsc.exists():
            raise SystemExit("TypeScript compiler not found: run `npm ci` in web/ first")
        subprocess.run(
            [str(tsc), str(WEB / "src" / "lib" / "engine.ts"), "--ignoreConfig",
             "--outDir", tmp, "--target", "es2022", "--module", "es2022", "--skipLibCheck"],
            check=True, cwd=WEB)
        (pathlib.Path(tmp) / "package.json").write_text('{"type":"module"}')
        res = subprocess.run(
            ["node", str(WEB / "scripts" / "engine-prices.mjs"),
             str(pathlib.Path(tmp) / "engine.js"), str(bundle / "hours")],
            check=True, capture_output=True, text=True)
    return json.loads(res.stdout)


def compare(py: dict, ts: dict) -> list:
    """Every disagreement, as readable strings. Empty means the port is faithful."""
    bad = []
    if py.keys() != ts.keys():
        bad.append(f"hour sets differ: {sorted(set(py) ^ set(ts))[:5]}")
    for hour in sorted(py.keys() & ts.keys()):
        for mode in DERATE_MODES:
            a, b = py[hour][mode], ts[hour][mode]
            for k in ("delta", "fitted"):
                x, y = a[k], b[k]
                if (x is None) != (y is None) or (
                        x is not None and abs(x - y) > 1e-12 * max(1.0, abs(x))):
                    bad.append(f"{hour} {mode}: {k} python={x!r} typescript={y!r}")
            if a["prices"].keys() != b["prices"].keys():
                bad.append(f"{hour} {mode}: scenario sets differ")
                continue
            for name, pa in a["prices"].items():
                pb = b["prices"][name]
                if pa["price"] != pb["price"] or pa["binding"] != pb["binding"]:
                    bad.append(f"{hour} {mode} {name}: python={pa} typescript={pb}")
    return bad


def main() -> int:
    py = python_prices(BUNDLE)
    ts = typescript_prices(BUNDLE)
    bad = compare(py, ts)
    n = sum(len(m["prices"]) for h in py.values() for m in h.values())
    skipped = {mode: sum(1 for h in py.values() if h[mode]["delta"] is None)
               for mode in DERATE_MODES}
    print(f"{len(py)} hours x {len(DERATE_MODES)} modes: {n} clears compared; "
          f"hours with no valid derate per mode: {skipped}")
    if bad:
        print(f"\n{len(bad)} DISAGREEMENTS between the Python and TypeScript engines:")
        for line in bad[:40]:
            print("  " + line)
        return 1
    print("Python and TypeScript engines agree on every clear.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
