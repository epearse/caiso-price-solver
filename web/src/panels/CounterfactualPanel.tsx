import { useEffect, useState } from 'react';
import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer,
         ReferenceLine, Cell } from 'recharts';
import { api, DERATE_MODES, LEGACY_DERATE_MODE } from '../lib/api';
import type { CFVirtual, CFModesSample, CFModeSummary, DerateMode } from '../lib/api';
import { usd, signedUsd, pct, num, MONTHS } from '../lib/format';
import { DERATE_LABEL, DERATE_SHORT, DERATE_HINT } from '../lib/derate';
import { Card, Stat, Spinner } from '../components/ui';

const axis = { stroke: 'var(--border-2)', tick: { fill: 'var(--text-muted)', fontSize: 11 } };

function tip(v: number) { return signedUsd(v); }

const signedMusd = (v: number | null | undefined) =>
  v === null || v === undefined || !isFinite(v) ? '—'
    : `${v >= 0 ? '+' : '−'}$${Math.abs(v / 1e6).toFixed(0)}M`;

const tone = (v: number | null | undefined) =>
  v === null || v === undefined ? '' : v > 0 ? 'text-[var(--diverge-pos)]' : v < 0 ? 'text-[var(--diverge-neg)]' : '';

const th = 'px-2 py-1.5 text-right text-[10px] font-medium uppercase tracking-wider text-[var(--text-muted)]';
const td = 'tabular px-2 py-1.5 text-right text-[12px]';

/**
 * The comparison across derate treatments. `fullYear` decides how it is described and
 * whether a dollar total is shown: a total over a 120-hour sample would mean nothing.
 */
function ModeTable({ modes, fullYear }: {
  modes: Partial<Record<DerateMode, CFModeSummary>>; fullYear: boolean;
}) {
  const rows = DERATE_MODES.filter((m) => modes[m]).map((m) => ({ m, s: modes[m]! }));
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse">
        <thead>
          <tr className="border-b border-[var(--border-1)]">
            <th className={`${th} text-left`}>Derate treatment</th>
            <th className={th}>Mean, unweighted</th>
            <th className={th}>Median</th>
            <th className={th}>Load-weighted mean</th>
            <th className={th}>Hours raised</th>
            {fullYear && <th className={th}>Annual effect</th>}
            <th className={th}>Net virtual, as modelled</th>
            <th className={th}>Hours</th>
            <th className={th}>Skipped</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ m, s }) => (
            <tr key={m} className="border-b border-[var(--border-1)] last:border-0">
              <td className="px-2 py-1.5 text-[12px] text-[var(--text-primary)]">
                {DERATE_LABEL[m]}
              </td>
              <td className={`${td} ${tone(s.overall.mean)}`}>{signedUsd(s.overall.mean)}</td>
              <td className={`${td} ${tone(s.overall.median)}`}>{signedUsd(s.overall.median)}</td>
              <td className={`${td} font-semibold ${tone(s.overall.load_weighted_mean)}`}>
                {signedUsd(s.overall.load_weighted_mean)}
              </td>
              <td className={td}>{pct(s.overall.share_positive)}</td>
              {fullYear && (
                <td className={`${td} ${tone(s.overall.cost_usd)}`}>
                  {signedMusd(s.overall.cost_usd)}
                </td>
              )}
              <td className={td}>
                {s.net_virtual?.net_supply_engine === undefined ? '—'
                  : `${num(Math.abs(s.net_virtual.net_supply_engine))} MW net ${
                      s.net_virtual.net_supply_engine >= 0 ? 'supply' : 'demand'}`}
              </td>
              <td className={td}>{num(s.overall.n)}</td>
              <td className={td}>{num(s.overall.n_skipped)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function CounterfactualPanel() {
  const [cf, setCf] = useState<CFVirtual | null>(null);
  const [sample, setSample] = useState<CFModesSample | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [mode, setMode] = useState<DerateMode | null>(null);
  useEffect(() => {
    api.cfVirtual().then(setCf).catch((e) => setErr(String(e)));
    // optional: only present once derate_sample.py has been run for this bundle
    api.cfModesSample().then(setSample).catch(() => setSample(null));
  }, []);

  if (err) return <Card title="Virtual bid counterfactual"><p className="text-[12px] text-[var(--crit)]">{err}</p></Card>;
  if (!cf) return <Card title="Virtual bid counterfactual"><Spinner label="loading…" /></Card>;

  // A bundle exported before the derate modes existed has only the original treatment
  // for the full year; the three-way comparison then comes from the exported sample.
  const yearModes = cf.modes ?? {};
  const haveYearModes = DERATE_MODES.filter((m) => yearModes[m]).length > 1;
  const compare = haveYearModes ? yearModes : sample?.modes;
  const compared = compare ? DERATE_MODES.filter((m) => compare[m]) : [];
  const signs = new Set(compared.map((m) => Math.sign(compare![m]!.overall.mean)));
  const signFlips = signs.size > 1;
  const anyNet = compared.length ? compare![compared[0]]!.net_virtual : undefined;

  // Detail view: any full-year mode that exists, defaulting to the declared default.
  const detailModes: DerateMode[] = haveYearModes
    ? DERATE_MODES.filter((m) => yearModes[m]) : [LEGACY_DERATE_MODE];
  const active: DerateMode = mode && detailModes.includes(mode) ? mode
    : cf.default_mode && detailModes.includes(cf.default_mode) ? cf.default_mode
    : detailModes[0];
  const o = yearModes[active]?.overall ?? cf.overall;
  const lw = yearModes[active]?.overall.load_weighted_mean;
  const cost = yearModes[active]?.overall.cost_usd;
  const monthly = (yearModes[active]?.monthly ?? cf.monthly)
    .map((m) => ({ ...m, name: MONTHS[m.month - 1] }));
  const hourly: number[] = cf.series_by_mode?.[active]
    ?? (active === LEGACY_DERATE_MODE ? cf.series.map((s) => s.delta_price) : []);

  // Distribution of the hourly price impact, binned.
  const bins: { x: number; n: number }[] = [];
  const lo = -26, hi = 26, w = 1;
  for (let b = lo; b < hi; b += w) bins.push({ x: b + w / 2, n: 0 });
  for (const v of hourly) {
    const i = Math.floor((v - lo) / w);
    if (i >= 0 && i < bins.length) bins[i].n++;
  }

  return (
    <div className="space-y-5">
      <Card title="Does the answer survive the choice of derate treatment?"
        subtitle={haveYearModes
          ? 'Every priced hour of 2025 cleared with and without convergence bids, under each of three treatments of the availability derate.'
          : compare ? `${sample!.n_hours} exported hours cleared with and without convergence bids, under each of three treatments of the availability derate. A sample, not the year.`
          : 'The comparison across derate treatments has not been built for this dataset.'}>
        {compare ? (
          <>
            <ModeTable modes={compare} fullYear={haveYearModes} />
            <p className="mt-4 text-[12px] leading-relaxed text-[var(--text-secondary)]">
              <strong className="text-[var(--text-primary)]">
                {signFlips
                  ? 'The sign of the effect depends on the derate treatment.'
                  : 'The sign of the effect is the same under all three treatments.'}
              </strong>{' '}
              The derate stands for physical capacity that is offered but undeliverable, which
              does not describe a financial bid. The original treatment nevertheless derated
              virtual supply to about 70% while counting virtual demand in full, so a trader with
              equal buy and sell volume looked like a net buyer and removing virtuals mechanically
              lowered the modelled price.
              {anyNet && (
                <> At the realised system price virtual bids are, undiscounted, a net{' '}
                  {anyNet.net_supply_raw >= 0 ? 'supply' : 'demand'} of{' '}
                  {num(Math.abs(anyNet.net_supply_raw))} MW on average (net supply in{' '}
                  {pct(anyNet.share_net_supply_raw, 0)} of hours); the “Net virtual, as modelled” column
                  shows what each treatment turns that into.</>
              )}{' '}
              No treatment is provably right: some virtual bids do fail to clear because of
              congestion at their node, on both sides, and without a network model no single
              scalar is exact.
            </p>
            {!haveYearModes && (
              <p className="mt-2 text-[12px] leading-relaxed text-[var(--text-secondary)]">
                <strong className="text-[var(--text-primary)]">This is a sample.</strong>{' '}
                {sample!.caveat} Under the original treatment the sample mean is{' '}
                {signedUsd(compare[LEGACY_DERATE_MODE]?.overall.mean)} against{' '}
                {signedUsd(cf.overall.mean)} for the full year, so the magnitudes here are not
                the year’s. The full-year run under the other two treatments has not been done;
                whether the sign also flips over the whole year is not yet known.
              </p>
            )}
            <p className="mt-2 text-[10.5px] leading-relaxed text-[var(--text-muted)]">
              “Load-weighted” weights each hour by ISO load, so a 6 p.m. peak counts for more than
              3 a.m.; “unweighted” counts every hour the same.
              {haveYearModes && ' “Annual effect” is price change × ISO load, summed: the day-ahead energy cost effect, system price only.'}{' '}
              None of this is a procurement cost — it excludes real-time settlement, uplift and
              congestion, and commitment is frozen. “Skipped” are hours where no valid derate
              could be fitted under that treatment.
            </p>
          </>
        ) : (
          <p className="text-[12px] leading-relaxed text-[var(--text-secondary)]">
            Only the original treatment (all supply derated, virtual demand not) is available
            below. On other data the sign of its result did not survive a change of treatment, so
            it should not be read as the effect of virtual bidding.
          </p>
        )}
      </Card>

      <Card title={`Full year — ${DERATE_LABEL[active]}`}
        subtitle={DERATE_HINT[active]}
        right={detailModes.length > 1 ? (
          <div className="flex gap-0.5 rounded-md border border-[var(--border-1)] p-0.5">
            {detailModes.map((m) => (
              <button key={m} onClick={() => setMode(m)}
                className={`rounded px-2.5 py-1 text-[11px] font-medium ${
                  active === m ? 'bg-[var(--surface-2)] text-[var(--text-primary)]'
                               : 'text-[var(--text-muted)]'}`}>{DERATE_SHORT[m]}</button>
            ))}
          </div>) : undefined}>
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
          <Stat label="Mean impact, unweighted" size="lg" tone={o.mean > 0 ? 'pos' : 'neg'}
            value={signedUsd(o.mean)} sub="per MWh, every hour weighted equally" />
          {lw !== undefined ? (
            <Stat label="Load-weighted mean" size="lg"
              tone={lw === null ? 'neutral' : lw > 0 ? 'pos' : 'neg'}
              value={signedUsd(lw)}
              sub={cost === null || cost === undefined ? 'per MWh of ISO load'
                : `per MWh of ISO load · ${signedMusd(cost)} over the year`} />
          ) : (
            <Stat label="Load-weighted mean" size="lg" value="—" sub="needs the full-year rerun" />
          )}
          <Stat label="Median impact" size="lg" value={signedUsd(o.median)} sub="typical hour" />
          <Stat label="Hours moved" size="lg" value={pct(o.pct_hours_moved)} sub={`of ${num(o.n)} hours`} />
          <Stat label="5–95% range" size="lg"
            value={`${signedUsd(o.p05)} … ${signedUsd(o.p95)}`} sub="hourly impact" />
        </div>
        <p className="mt-4 text-[12px] leading-relaxed text-[var(--text-secondary)]">
          Under this treatment, virtual bids {o.mean >= 0 ? 'raised' : 'lowered'} the modelled
          system energy price by an unweighted average of{' '}
          <strong className="text-[var(--text-primary)]">{usd(Math.abs(o.mean))}/MWh</strong> across
          2025 (median {signedUsd(o.median)}).
          {active === LEGACY_DERATE_MODE && (
            <> This is the figure the project originally reported. It is a consequence of the
              derate treatment as much as of the bids, and should be read with the table above.</>
          )}
        </p>
      </Card>

      <div className="grid gap-5 lg:grid-cols-2">
        <Card title="Impact by month"
          subtitle={`Unweighted mean hourly change in system energy price — ${DERATE_SHORT[active]}.`}>
          <ResponsiveContainer width="100%" height={280}>
            <BarChart data={monthly} margin={{ top: 8, right: 8, left: 0, bottom: 4 }}>
              <CartesianGrid stroke="var(--border-1)" vertical={false} />
              <XAxis dataKey="name" {...axis} />
              <YAxis {...axis} tickFormatter={(v) => `$${v}`} width={48} />
              <Tooltip
                contentStyle={{ background: 'var(--surface-2)', border: '1px solid var(--border-2)',
                  borderRadius: 6, fontSize: 12 }}
                labelStyle={{ color: 'var(--text-secondary)' }}
                formatter={(v) => [tip(Number(v)), 'mean impact']} />
              <ReferenceLine y={0} stroke="var(--border-2)" />
              <Bar dataKey="mean" radius={[3, 3, 0, 0]} isAnimationActive={false}>
                {monthly.map((m) => (
                  <Cell key={m.month}
                    fill={m.mean >= 0 ? 'var(--diverge-pos)' : 'var(--diverge-neg)'} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
          <p className="mt-1 text-[10.5px] text-[var(--text-muted)]">
            Red = virtuals pushed price up, blue = pushed it down.
          </p>
        </Card>

        <Card title="Distribution of hourly impact"
          subtitle={`How often virtuals moved price by how much, across ${num(hourly.length)} hours — ${DERATE_SHORT[active]}.`}>
          <ResponsiveContainer width="100%" height={280}>
            <BarChart data={bins} margin={{ top: 8, right: 8, left: 0, bottom: 4 }}>
              <CartesianGrid stroke="var(--border-1)" vertical={false} />
              <XAxis dataKey="x" {...axis} tickFormatter={(v) => `$${v}`} />
              <YAxis {...axis} width={48} />
              <Tooltip
                contentStyle={{ background: 'var(--surface-2)', border: '1px solid var(--border-2)',
                  borderRadius: 6, fontSize: 12 }}
                labelFormatter={(v) => `${signedUsd(Number(v))}/MWh`}
                formatter={(v) => [`${Number(v)} hours`, '']} />
              <ReferenceLine x={0} stroke="var(--text-muted)" strokeDasharray="3 3" />
              <Bar dataKey="n" radius={[2, 2, 0, 0]} isAnimationActive={false}>
                {bins.map((b, i) => (
                  <Cell key={i} fill={b.x >= 0 ? 'var(--diverge-pos)' : 'var(--diverge-neg)'} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
          <p className="mt-1 text-[10.5px] text-[var(--text-muted)]">
            Hours beyond ±$26 are not drawn.
          </p>
        </Card>
      </div>

      <Card title="Method"
        subtitle="Why this is a counterfactual rather than a correlation — and what it does not measure.">
        <div className="space-y-2 text-[12px] leading-relaxed text-[var(--text-secondary)]">
          <p>
            The price is produced by intersecting the aggregate supply and demand curves built
            from the submitted bids. Removing virtual bids removes their blocks from those curves
            and the market is <em>re-cleared</em>; nothing is inferred from a fitted coefficient.
          </p>
          <p>
            The supply-availability derate is held at the value implied by the realised price that
            hour, so the unmodified case lands on CAISO's published price to within bid-price
            granularity — a median of 2&cent; — under every treatment. It cannot match to the cent
            in general: the engine clears at a <em>submitted bid price</em>, while CAISO's energy
            price is an LP dual that happens to equal one only about a fifth of the time. The
            derate stands for transmission limits and reserve obligations, which do not change
            because a virtual bid was or was not submitted — but that same physical reading is
            why applying it to virtual bids at all is a choice, and the result is sensitive to it.
          </p>
          <p className="text-[var(--text-muted)]">
            Limitations: this is a change in the <em>system</em> day-ahead energy price, and
            (weighted by ISO load) a day-ahead energy cost effect. It is not the effect of virtual
            bidding on the cost of procurement. There are no real-time prices, no uplift (bid cost
            recovery, residual unit commitment) and no congestion costs here, and because the
            derate is held fixed, commitment cannot respond — so neither the claimed benefit of
            virtual bidding (better commitment) nor the claimed harm (extra commitment paid
            through uplift) can appear. The engine has no network model; nodal congestion effects
            of virtuals are captured only through the basis model, which is statistical.
          </p>
        </div>
      </Card>
    </div>
  );
}
