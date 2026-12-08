import type { DerateMode, Meta } from './api';
import { LEGACY_DERATE_MODE } from './api';

/** Wording for the three derate treatments, in one place so every tab says the same thing. */
export const DERATE_LABEL: Record<DerateMode, string> = {
  physical_only: 'Physical supply only',
  symmetric: 'Both virtual sides equally',
  all_supply: 'All supply incl. virtual (original)',
};

export const DERATE_SHORT: Record<DerateMode, string> = {
  physical_only: 'physical only',
  symmetric: 'symmetric',
  all_supply: 'all supply (original)',
};

export const DERATE_HINT: Record<DerateMode, string> = {
  physical_only:
    'Only physical offers are derated; virtual supply and virtual demand both count in full.',
  symmetric:
    'All supply and virtual demand are scaled by the same factor, so a virtual buy and a virtual sell of equal size cancel.',
  all_supply:
    'How the project was first built: virtual supply is derated to about 70% while virtual demand counts in full, so virtuals look like net buyers and removing them mechanically lowers the price.',
};

/**
 * States which derate treatment a precomputed whole-year sweep was run under. A
 * bundle exported before the modes existed carries no record, and was all_supply.
 */
export function DerateNote({ meta, analysis }: { meta: Meta | null; analysis: string }) {
  const mode = meta?.derate?.analysis?.[analysis] ?? LEGACY_DERATE_MODE;
  const legacy = mode === LEGACY_DERATE_MODE;
  return (
    <div className="rounded-md border border-[var(--border-1)] bg-[var(--surface-1)] px-4 py-2.5 text-[11.5px] leading-relaxed text-[var(--text-secondary)]">
      <strong className="text-[var(--text-primary)]">Derate treatment: {DERATE_LABEL[mode]}.</strong>{' '}
      {legacy ? (
        <>These rankings were computed with virtual supply derated to about 70% and virtual
          demand counted in full. That asymmetry makes every virtual bidder look more like a
          net buyer than it is, so the sign and size of a <em>virtual</em> bidder’s price impact
          here should not be relied on until the sweep is rerun under another treatment. Physical
          bidders are less affected.</>
      ) : (
        <>How a virtual bidder’s impact is signed depends on this choice; the original
          treatment derated virtual supply but not virtual demand.</>
      )}
    </div>
  );
}
