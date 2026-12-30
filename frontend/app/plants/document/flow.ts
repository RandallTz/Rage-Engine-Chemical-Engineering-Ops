/** Order of the blocks of one level along their streams. Drawing and reading order only. */
import { childrenOf, streamsIn } from './edit';
import type { Endpoint, Plant } from './contract';

/** Steps from the start to each node by its longest path. A connection that closes a loop is left out. */
export function flowRanks(nodes: readonly string[], links: readonly (readonly [string, string])[]): Map<string, number> {
  const next = new Map<string, string[]>(nodes.map((n) => [n, []])), state = new Map<string, 'open' | 'done'>(), last: string[] = [];
  for (const [a, b] of links) if (next.has(a) && next.has(b)) next.get(a)!.push(b);
  const forward = new Map<string, string[]>(nodes.map((n) => [n, []]));
  const visit = (n: string) => {
    state.set(n, 'open');
    for (const m of next.get(n)!) { if (state.get(m) === 'open') continue; forward.get(n)!.push(m); if (!state.has(m)) visit(m); }
    state.set(n, 'done'); last.push(n);
  };
  for (const n of nodes) if (!state.has(n)) visit(n);
  const rank = new Map(nodes.map((n) => [n, 0]));
  for (const n of last.reverse()) for (const m of forward.get(n)!) rank.set(m, Math.max(rank.get(m)!, rank.get(n)! + 1));
  return rank;
}
const nodeOf = (e: Endpoint) => ('material' in e ? e.material : 'boundary' in e ? `@${e.boundary}` : e.block);
/** The blocks of a level in the order in which the material goes through them. */
export function blocksInOrder(plant: Plant, level: string | null) {
  const blocks = childrenOf(plant, level), rank = flowRanks(blocks.map((b) => b.id), streamsIn(plant, level).map((s) => [nodeOf(s.from), nodeOf(s.to)]));
  return blocks.map((b, i) => ({ b, i })).sort((x, y) => rank.get(x.b.id)! - rank.get(y.b.id)! || x.i - y.i).map((x) => x.b);
}
