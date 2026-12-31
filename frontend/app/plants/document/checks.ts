/** What a plant still needs. Structure and declared data only: no balance, property or feasibility is evaluated. */
import { CONDITIONS, QUANTITIES, equipmentPorts, LEAST_MIXED, type ConditionId, type QuantityId } from './kinds';
import { boundaryStreams, childrenOf, streamName, streamsIn } from './edit';
import { equipmentFlowsheet, FLOWSHEET_INSTANCES } from './flowsheet';
import type { Block, Plant, Quantity, RawMaterial, Stream } from './contract';

/** `level` is the block whose contents show the item (null: the whole plant); `select` is what to select there. */
export type Finding = { id: string; severity: 'missing' | 'wrong' | 'unchecked' | 'unavailable'; phase: 'substances' | 'materials' | 'plant'; level: string | null; select: string | null; subject: string; message: string; /** The field that the Engine refuses, for example `conditions.pressure`. */ field?: string };
/** Something to complete or correct. The rest is information. */
export const isPending = (f: Finding) => f.severity === 'missing' || f.severity === 'wrong';
/** Answer of the units service for one spelling. */
export type UnitReading = { valid: boolean; magnitudes: string[] };
export type PackageAdmission = { id: string; version: string; admitted: string[] };
export type Evidence = { units: ReadonlyMap<string, UnitReading>; packages: PackageAdmission[] | null };
type Used = { quantity: QuantityId; value: Quantity; label: string; level: string | null; select: string; subject: string };

export function quantitiesOf(plant: Plant): Used[] {
  const rows: Used[] = [];
  const add = (quantity: QuantityId, value: Quantity | null | undefined, label: string, at: Pick<Used, 'level' | 'select' | 'subject'>) => { if (value) rows.push({ quantity, value, label, ...at }); };
  for (const m of plant.materials) if (m.role === 'raw_material') {
    const at = { level: null, select: m.id, subject: m.name };
    add('temperature', m.temperature, 'temperature', at); add('pressure', m.pressure, 'pressure', at); add('amount', m.amount, 'amount', at); add('length', m.pieceSize, 'piece size', at);
    for (const [key, q] of Object.entries(m.composition.fractions)) add('fraction', q, `fraction of ${plant.substances.find((s) => s.id === key)?.name}`, at);
  }
  for (const b of plant.blocks) {
    const at = { level: b.parent, select: b.id, subject: b.name };
    for (const [key, q] of Object.entries(b.conditions)) add(CONDITIONS[key as ConditionId].quantity, q, CONDITIONS[key as ConditionId].label.toLowerCase(), at);
    if (b.basis.type === 'assumed') for (const d of b.basis.declarations) add(d.kind === 'energy_use' ? 'energy_use' : 'fraction', d.value, d.kind.replace('_', ' '), at);
  }
  return rows;
}
export const unitsOf = (plant: Plant) => [...new Set(quantitiesOf(plant).map((row) => row.value.unit))].sort();


/** Why the fractions of a material cannot be read as a whole, or null when they add up. `short` fits beside a drawing. */
export function compositionProblem({ fractions: given }: Pick<RawMaterial['composition'], 'fractions'>): { severity: 'missing' | 'wrong' | 'unchecked'; message: string; short: string } | null {
  const fractions = Object.values(given);
  if (!fractions.length) return { severity: 'missing', message: 'Give its composition.', short: 'No composition yet' };
  // Fractions written with one plain unit can be added as typed; other spellings are left to the units service.
  if (fractions.every((q) => q.unit === '1') || fractions.every((q) => q.unit === 'percent')) {
    const whole = fractions[0].unit === '1' ? 1 : 100, sum = fractions.reduce((total, q) => total + Number(q.text), 0), text = Number(sum.toPrecision(6));
    return Math.abs(sum - whole) > whole * 1e-6 ? { severity: 'wrong', message: `Its composition adds up to ${text}, not ${whole}.`, short: `Adds up to ${text}, not ${whole}` } : null;
  }
  const units = [...new Set(fractions.map((q) => `"${q.unit}"`))].sort();
  return { severity: 'unchecked', message: `The sum of its fractions was not checked, because they are written in ${units.join(' and ')}. Write all of them in "1" or all in "percent".`, short: 'Sum not checked' };
}
export function plantChecks(plant: Plant, evidence: Evidence): Finding[] {
  const out: Finding[] = [];
  const add = (severity: Finding['severity'], phase: Finding['phase'], level: string | null, select: string | null, subject: string, message: string) => out.push({ id: `${select ?? phase}:${out.length}`, severity, phase, level, select, subject, message });

  if (!plant.substances.length) add('missing', 'substances', null, null, 'Substances', 'Choose the substances of the process.');
  const pkg = plant.propertyPackage;
  if (!pkg) add('missing', 'substances', null, null, 'Property package', 'Choose how the properties of the substances are calculated.');
  else if (evidence.packages) {
    const published = evidence.packages.find((p) => p.id === pkg.id && p.version === pkg.version);
    if (!published) add('wrong', 'substances', null, null, 'Property package', `The Engine does not publish ${pkg.id} version ${pkg.version}.`);
    else for (const s of plant.substances) if (s.cas && !published.admitted.includes(s.cas)) add('wrong', 'substances', null, null, s.name, 'The chosen property package does not admit this substance.');
  }

  const raw = plant.materials.filter((m) => m.role === 'raw_material'), plantStreams = streamsIn(plant, null);
  if (!raw.length) add('missing', 'materials', null, null, 'Raw material', 'Add the raw material that enters the plant.');
  for (const m of plant.materials) {
    const say = (severity: Finding['severity'], message: string) => add(severity, 'materials', null, m.id, m.name, message);
    if (!plantStreams.some((s) => ('material' in s.from && s.from.material === m.id) || ('material' in s.to && s.to.material === m.id))) add('missing', 'plant', null, m.id, m.name, m.role === 'product' ? 'Nothing delivers this product.' : 'Connect it to what receives it.');
    if (m.role === 'product') continue;
    if (!m.state) say('missing', 'Say whether it is solid, liquid, gas or mixed.');
    const absent = ([['temperature', m.temperature], ['pressure', m.pressure], ['amount', m.amount]] as const).filter(([, v]) => !v).map(([name]) => name);
    if ((m.state === 'solid' || m.state === 'mixed') && !m.pieceSize) say('missing', 'Give the piece size of the solid.');
    if (absent.length) say('missing', `Give its ${absent.join(', ').replace(/, ([^,]*)$/, ' and $1')}.`);
    const sum = compositionProblem(m.composition); if (sum) say(sum.severity, sum.message);
  }
  if (!plant.materials.some((m) => m.role === 'product')) add('missing', 'materials', null, null, 'Product', 'Add the product that leaves the plant.');
  if (!childrenOf(plant, null).length) add('missing', 'plant', null, null, 'Stages', 'Add the first stage or the first equipment of the process.');

  const openPorts = (b: Block, entering: Stream[], leaving: Stream[]) => {
    const used = new Set([...entering.map((s) => ('port' in s.to ? s.to.port : '')), ...leaving.map((s) => ('port' in s.from ? s.from.port : ''))]);
    const open = equipmentPorts(b.kind).filter((p) => p.required && !used.has(p.id)).map((p) => p.label.toLowerCase());
    if (b.kind === 'mixer' && entering.length < LEAST_MIXED) open.unshift(entering.length ? 'a second inlet' : 'two inlets');
    return open;
  };
  const waiting = (id: string): boolean => childrenOf(plant, id).some((x) => { if (x.level !== 'equipment') return waiting(x.id); const { entering, leaving } = boundaryStreams(plant, x.id); return openPorts(x, entering, leaving).length > 0; });
  for (const b of plant.blocks) {
    const say = (severity: Finding['severity'], message: string) => add(severity, 'plant', b.parent, b.id, b.name, message);
    const inside = childrenOf(plant, b.id), { entering, leaving } = boundaryStreams(plant, b.id);
    if (b.level === 'equipment') {
      const open = openPorts(b, entering, leaving);
      if (open.length) say('missing', `Not connected: ${open.join(', ')}.`);
    } else {
      // When its own equipment says that it is not connected, saying it again for the stage and the operation adds nothing.
      if (!waiting(b.id)) { if (!entering.length) say('missing', 'Nothing enters it.'); if (!leaving.length) say('missing', 'Nothing leaves it.'); }
      const parts = b.level === 'stage' ? 'operation' : 'equipment';
      if (b.basis.type === 'calculated' && !inside.length) say('missing', `Open it and add the ${b.level === 'stage' ? 'operations' : 'equipment'} that calculate it, or mark it as assumed.`);
      if (inside.length) {
        const continued = new Set(streamsIn(plant, b.id).flatMap((s) => ('boundary' in s.from ? [s.from.boundary] : 'boundary' in s.to ? [s.to.boundary] : [])));
        for (const s of entering) if (!continued.has(s.id)) add('missing', 'plant', b.id, s.id, b.name, `Stream ${streamName(plant, s)} enters it but goes to no ${parts}.`);
        for (const s of leaving) if (!continued.has(s.id)) add('missing', 'plant', b.id, s.id, b.name, `Stream ${streamName(plant, s)} leaves it but comes from no ${parts}.`);
      }
    }
    if (b.basis.type === 'assumed') {
      if (!b.basis.declarations.length) say('missing', 'It is assumed: declare a yield, a recovery or an energy use.');
      for (const d of b.basis.declarations) {
        const kind = d.kind.replace('_', ' ');
        if (!d.value || (d.kind === 'yield' && (!d.product || !d.reference)) || (d.kind === 'recovery' && (!d.substance || !d.stream))) say('missing', `Complete the declared ${kind}.`);
        if (!d.source.trim()) say('missing', `Write the source of the declared ${kind}.`);
      }
    }
  }
  for (const row of quantitiesOf(plant)) {
    const reading = evidence.units.get(row.value.unit), accepted: readonly string[] = QUANTITIES[row.quantity].magnitudes;
    if (reading && !(reading.valid && reading.magnitudes.some((m) => accepted.includes(m)))) add('wrong', plant.materials.some((m) => m.id === row.select) ? 'materials' : 'plant', row.level, row.select, row.subject, `"${row.value.unit}" is not a unit for its ${row.label}.`);
  }
  const instances = equipmentFlowsheet(plant).instances.length;
  if (instances > FLOWSHEET_INSTANCES) add('unavailable', 'plant', null, null, 'Equipment', `The Engine solves at most ${FLOWSHEET_INSTANCES} units together; this plant has ${instances}.`);
  return out;
}
