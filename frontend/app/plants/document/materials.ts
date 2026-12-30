/** The substances at each step of one level: what the person gave, and an empty place for what the Engine must calculate.
 *
 *  A share is the given amount multiplied by the given fraction. It is formed only when both are of the same kind (mass
 *  with mass, moles with moles) and the fraction is written in "1" or "percent", so no unit is converted here. Nothing
 *  is deduced past a block: that is a balance, and balances belong to the Engine. */
import type { UnitReading } from './checks';
import { at, type Plant, type Quantity, type RawMaterial } from './contract';
import { boundaryStreams, rootStream, streamName } from './edit';
import { blocksInOrder } from './flow';

export type Share = { substance: string; fraction: number | null; amount: number | null };
export type Given = { basis: 'mass' | 'mole'; shares: Share[]; fractions: number | null; amount: number | null; unit: string | null };
export type Step = { id: string; title: string; kind: 'enters' | 'after' | 'leaves'; given: Given | null };
const KINDS = { mass: ['caudal_masico', 'masa'], mole: ['caudal_molar', 'cantidad'] } as const;

export const plainFraction = (q: Quantity | undefined): number | null => (!q ? null : q.unit === '1' ? Number(q.text) : q.unit === 'percent' ? Number(q.text) / 100 : null);
export function givenOf(plant: Plant, m: RawMaterial, units: ReadonlyMap<string, UnitReading>): Given | null {
  const { basis, fractions } = m.composition, names = units.get(m.amount?.unit ?? '')?.magnitudes ?? [];
  if (!Object.keys(fractions).length && !m.amount) return null;
  const total = m.amount && names.some((n) => (KINDS[basis] as readonly string[]).includes(n)) ? Number(m.amount.text) : null;
  const shares = plant.substances.map((s): Share => { const fraction = plainFraction(at(fractions, s.id)); return { substance: s.id, fraction, amount: total !== null && fraction !== null ? total * fraction : null }; });
  const known = shares.filter((s) => s.fraction !== null), all = known.length > 0 && known.length === Object.keys(fractions).length;
  return { basis, shares, fractions: all ? known.reduce((sum, s) => sum + s.fraction!, 0) : null, amount: m.amount ? Number(m.amount.text) : null, unit: m.amount?.unit ?? null };
}
export function materialSteps(plant: Plant, level: string | null, units: ReadonlyMap<string, UnitReading>): Step[] {
  const raw = (id: string) => plant.materials.find((m): m is RawMaterial => m.id === id && m.role === 'raw_material');
  const enters: Step[] = level === null
    ? plant.materials.filter((m) => m.role === 'raw_material').map((m) => ({ id: m.id, title: m.name, kind: 'enters', given: givenOf(plant, m, units) }))
    : boundaryStreams(plant, level).entering.map((s) => { const { from } = rootStream(plant, s), m = 'material' in from ? raw(from.material) : undefined; return { id: s.id, title: m ? m.name : `Stream ${streamName(plant, s)}`, kind: 'enters', given: m ? givenOf(plant, m, units) : null }; });
  const after = blocksInOrder(plant, level).map((b): Step => ({ id: b.id, title: b.name, kind: 'after', given: null }));
  const leaves = level === null ? plant.materials.filter((m) => m.role === 'product').map((m): Step => ({ id: m.id, title: m.name, kind: 'leaves', given: null })) : [];
  return [...enters, ...after, ...leaves];
}
