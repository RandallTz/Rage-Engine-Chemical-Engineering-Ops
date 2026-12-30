/** Where the substances of one level can be looked at: what enters, what leaves each block, and the products.
 *  Places only. Every amount, percent, fraction and sum comes from Python (`engine/materials.ts`). */
import type { Plant, Quantity, Stream } from './contract';
import { boundaryStreams, rootStream, streamName } from './edit';
import { blocksInOrder } from './flow';
import { equipmentPorts } from './kinds';

/** `material`: a raw material, whose given data can be shown. `stream`: the outermost stream, which carries the calculated values.
 *  `detail` names the stream when a block has several outlets. `id` is the material or block, or the stream when a block has several. */
export type Step = { id: string; title: string; detail: string | null; kind: 'enters' | 'after' | 'leaves'; block: string | null; material: string | null; stream: string | null };

/** Only for the width of the coloured bars until they take `engine.material(id, basis).shares`; remove it then. Never show it as a number. */
export type Share = { substance: string; fraction: number | null; amount: number | null };
export const plainFraction = (q: Quantity | undefined): number | null => (!q ? null : q.unit === '1' ? Number(q.text) : q.unit === 'percent' ? Number(q.text) / 100 : null);

export function materialSteps(plant: Plant, level: string | null): Step[] {
  const raws = plant.materials.filter((m) => m.role === 'raw_material'), products = plant.materials.filter((m) => m.role === 'product');
  const enters = level === null
    ? raws.map((m): Step => ({ id: m.id, title: m.name, detail: null, kind: 'enters', block: null, material: m.id, stream: null }))
    : boundaryStreams(plant, level).entering.map((s): Step => {
      const root = rootStream(plant, s), from = root.from, m = 'material' in from ? raws.find((x) => x.id === from.material) : undefined;
      return { id: s.id, title: m ? m.name : `Stream ${streamName(plant, s)}`, detail: null, kind: 'enters', block: null, material: m?.id ?? null, stream: root.id };
    });
  const carriesMaterial = (s: Stream) => { const from = s.from; return !('port' in from) || equipmentPorts(plant.blocks.find((b) => b.id === from.block)!.kind).find((x) => x.id === from.port)?.kind === 'material'; };
  const product = (id: string) => products.find((m) => m.id === id);
  const after = blocksInOrder(plant, level).flatMap((b): Step[] => {
    const all = boundaryStreams(plant, b.id).leaving.filter(carriesMaterial), own = all.filter((s) => !('material' in s.to && product(s.to.material)));
    if (all.length && !own.length) return [];      // everything goes to products, which have their own place
    if (!own.length) return [{ id: b.id, title: b.name, detail: null, kind: 'after', block: b.id, material: null, stream: null }];
    return own.map((s) => ({ id: all.length === 1 ? b.id : s.id, title: b.name, detail: all.length === 1 ? null : `Stream ${streamName(plant, s)}`, kind: 'after', block: b.id, material: null, stream: rootStream(plant, s).id }));
  });
  const leaves = level === null ? products.map((m): Step => { const s = plant.streams.find((x) => 'material' in x.to && x.to.material === m.id); return { id: m.id, title: m.name, detail: null, kind: 'leaves', block: null, material: null, stream: s ? rootStream(plant, s).id : null }; }) : [];
  return [...enters, ...after, ...leaves];
}
