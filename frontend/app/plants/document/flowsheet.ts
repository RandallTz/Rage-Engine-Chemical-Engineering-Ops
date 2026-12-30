/** Maps the equipment level of a plant to the parts of the Engine's flowsheet contract (`rage.flowsheet` v1).
 *
 * A stream drawn at stage level is one connection between two equipment ports once every level it crosses continues it.
 * The result is a proposal: without published templates there is no executable flowsheet, and heat and work
 * connections still need the coupling that the Engine asks for (`heat`, `work`).
 */
import type { FlowsheetConnection, FlowsheetEndpoint } from '../../../motores/modelo/flowsheet';
import { equipmentPorts } from './kinds';
import { findBlock, rootStream } from './edit';
import type { Plant, Stream, TemplateReference } from './contract';

export const FLOWSHEET_INSTANCES = 64;
export type EquipmentFlowsheet = {
  instances: { id: string; template: TemplateReference | null }[];
  connections: (Pick<FlowsheetConnection, 'id' | 'from' | 'to'> & { kind: 'material' | 'heat' | 'work' })[];
  /** Raw materials and products at an equipment port: exposed ports of the flowsheet. */
  exposures: { id: string; instance: string; port: string; material: string }[];
  /** Material connections to declare as recycles so that the rest has no cycle. */
  recycles: string[];
  /** Streams that do not reach an equipment port or a material at both ends. */
  unresolved: string[];
};
type End = { port: FlowsheetEndpoint } | { material: string } | null;

export function equipmentFlowsheet(plant: Plant): EquipmentFlowsheet {
  const inner = { from: new Map<string, Stream>(), to: new Map<string, Stream>() };
  for (const s of plant.streams) { if ('boundary' in s.to) inner.from.set(s.to.boundary, s); if ('boundary' in s.from) inner.to.set(s.from.boundary, s); }
  const resolve = (s: Stream, side: 'from' | 'to'): End => {
    const e = s[side];
    if ('material' in e) return { material: e.material };
    if ('port' in e) return { port: { instance: e.block, port: e.port } };
    const next = inner[side].get(s.id);
    return next ? resolve(next, side) : null;
  };
  const out: EquipmentFlowsheet = { instances: plant.blocks.filter((b) => b.level === 'equipment').map((b) => ({ id: b.id, template: b.template })), connections: [], exposures: [], recycles: [], unresolved: [] };
  for (const s of plant.streams) {
    if (rootStream(plant, s) !== s) continue;
    const a = resolve(s, 'from'), b = resolve(s, 'to');
    if (!a || !b) out.unresolved.push(s.id);
    else if ('port' in a && 'port' in b) out.connections.push({ id: s.id, from: a.port, to: b.port, kind: equipmentPorts(findBlock(plant, a.port.instance)!.kind).find((p) => p.id === a.port.port)!.kind });
    else if ('port' in a && 'material' in b) out.exposures.push({ id: s.id, instance: a.port.instance, port: a.port.port, material: b.material });
    else if ('port' in b && 'material' in a) out.exposures.push({ id: s.id, instance: b.port.instance, port: b.port.port, material: a.material });
  }
  const next = new Map<string, { id: string; to: string }[]>(), state = new Map<string, 'open' | 'done'>();
  for (const c of out.connections) if (c.kind === 'material') next.set(c.from.instance, [...(next.get(c.from.instance) ?? []), { id: c.id, to: c.to.instance }]);
  const visit = (node: string) => {
    state.set(node, 'open');
    for (const edge of next.get(node) ?? []) if (state.get(edge.to) === 'open') out.recycles.push(edge.id); else if (!state.has(edge.to)) visit(edge.to);
    state.set(node, 'done');
  };
  for (const row of out.instances) if (!state.has(row.id)) visit(row.id);
  return out;
}
