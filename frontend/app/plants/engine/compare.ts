/** Kept versions side by side: which data of the plant differ, and the results that belong to the same thing in each one.
 *  A substance is the same by its CAS number, or by its name without one, and a product stream by its product: so drawing one again does not split a row. */
import { at, type Plant, type Quantity, type Endpoint } from '../document/contract';
import { printed, type Measure } from './displayUnits';
import type { PlantResult } from './contract';
import { outputs, readOutput, variables } from './study';

export type Compared = { plant: Plant; result: PlantResult };
/** One line of the comparison: a cell for each version, null where it has no such datum. */
export type DataRow = { id: string; label: string; cells: (string | null)[] };
export type ResultRow = { id: string; place: string; label: string; measure: Measure; cells: (number | null)[] };

const substanceKey = (s: Plant['substances'][number]) => s.cas ?? s.name;
const said = (q: Quantity | null | undefined) => (q ? `${q.text} ${printed(q.unit).replace('percent', '%')}`.trim() : null);
/** What is drawn and how it is joined, without ids of streams, names, values or positions. */
export function drawing(plant: Plant): string {
  const end = (e: Endpoint): unknown => { if (!('boundary' in e)) return e; const outer = plant.streams.find((s) => s.id === e.boundary); return outer ? { boundary: [end(outer.from), end(outer.to)] } : e; };
  return JSON.stringify([plant.blocks.map((b) => JSON.stringify([b.id, b.parent, b.kind])).sort(), plant.streams.map((s) => JSON.stringify([s.parent, end(s.from), end(s.to)])).sort()]);
}
/** Compares `keys`, shows `cells`. */
type Candidate = DataRow & { keys: string[] };
export function differences(versions: readonly Compared[]): DataRow[] {
  const rows = new Map<string, Candidate>();
  const put = (i: number, id: string, label: string, text: string | null, key = text ?? '') => {
    const row = rows.get(id) ?? { id, label, cells: versions.map(() => null), keys: versions.map(() => '') };
    row.cells[i] = text; row.keys[i] = key; rows.set(id, row);
  };
  versions.forEach(({ plant }, i) => put(i, 'package', 'Property method', plant.propertyPackage && `${plant.propertyPackage.id}, version ${plant.propertyPackage.version}`));
  versions.forEach(({ plant }, i) => { for (const m of plant.materials) if (m.role === 'raw_material') {
    put(i, `state:${m.id}`, `${m.name}, state`, m.state);
    put(i, `basis:${m.id}`, `${m.name}, fractions in`, m.composition.basis === 'mass' ? 'mass' : 'moles');
    for (const s of plant.substances) { const q = at(m.composition.fractions, s.id); if (q) put(i, `fraction:${m.id}:${substanceKey(s)}`, `${m.name}, fraction of ${s.name}`, said(q), `${Number(q.text)} ${q.unit}`); }
  } });
  versions.forEach(({ plant }, i) => { for (const v of variables(plant)) put(i, v.id, `${v.place}, ${v.label.toLowerCase()}`, said(v.value), `${Number(v.value.text)} ${v.value.unit}`); });
  versions.forEach(({ plant, result }, i) => { for (const b of plant.blocks) if (b.template) put(i, `unit:${b.id}`, `${b.name}, calculated as`, `${result.equipment.find((e) => e.block === b.id)?.calculatedAs ?? b.template.id}, version ${b.template.version}`, `${b.template.id} ${b.template.version} ${b.template.fingerprint}`); });
  const drawn = versions.map(({ plant }) => drawing(plant)), kinds = [...new Set(drawn)];
  drawn.forEach((d, i) => put(i, 'drawing', 'Equipment and connections', `Drawing ${kinds.indexOf(d) + 1}`));
  return [...rows.values()].filter((r) => new Set(r.keys).size > 1).map(({ id, label, cells, keys }) => ({ id, label,
    // Two units published with the same name and version: the mark of their content tells them apart.
    cells: id.startsWith('unit:') && new Set(cells).size < new Set(keys).size ? cells.map((c, i) => c && `${c} (${keys[i].split(' ').at(-1)!.slice(0, 8)})`) : cells }));
}
/** What leaves the plant and what each equipment does. */
export function resultRows(versions: readonly Compared[]): ResultRow[] {
  const rows = new Map<string, ResultRow>();
  versions.forEach(({ plant, result }, i) => {
    const seen = new Map<string, number>(), names = new Map<string, string>();
    for (const s of result.streams) if (s.to.material) { const n = (seen.get(s.to.material) ?? 0) + 1; seen.set(s.to.material, n); names.set(s.id, `product:${s.to.material}:${n}`); }
    for (const o of outputs(plant, result)) {
      const [kind, owner, key] = o.id.split(':'), product = names.get(owner); if (kind !== 'equipment' && !product) continue;
      const substance = kind === 'share' ? plant.substances.find((s) => s.id === key) : null, id = kind === 'equipment' ? o.id : `${product}:${substance ? `share:${substanceKey(substance)}` : key}`;
      const row = rows.get(id) ?? { id, place: o.place.replace(/^Stream .*?, /, ''), label: o.label, measure: o.measure, cells: versions.map(() => null) };
      row.cells[i] = readOutput(result, o.id); rows.set(id, row);
    }
  });
  return [...rows.values()];
}
