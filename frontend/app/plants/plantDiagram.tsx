/** Draws one level of a plant with the block-diagram and process-symbols modules. Presentation only. */
import type { ReactNode } from 'react';
import type { DiagramEdge, DiagramEnd, DiagramNode } from '../../modules/block-diagram';
import { PROCESS_SYMBOLS, ProcessSymbol, type ProcessSymbolName } from '../../modules/process-symbols';
import { EQUIPMENT, equipmentPorts, kindsOf, STATES, type EquipmentId, type OperationId, OPERATIONS } from './document/kinds';
import { boundaryStreams, childrenOf, findBlock, offeredPorts, pathTo, rootStream, streamName, streamsIn, type Point } from './document/edit';
import { flowRanks } from './document/flow';
import { sameSpot, sendWhole, connectWhole, WHOLE, wholeBlocks, wholeSpots, wholeStreams, type Side, type Spot, type WholeStream } from './document/whole';
import { compositionText, MaterialBar } from './matter';
import { at, PlantError, type Block, type Endpoint, type Material, type Plant, type Stream } from './document/contract';
import { compositionProblem, isPending, type Finding } from './document/checks';
import { number } from './Calculation';
import type { MaterialValues } from './engine/usePlantEngine';
import styles from './plants.module.css';

const STAGE = { width: 200, height: 188 }, OPERATION = { width: 190, height: 84 }, FLAG = { width: 160, height: 66 }, GAP = 60;
/** A stream of the level above, drawn as a terminal in this level. */
export const terminalId = (stream: string) => `@${stream}`;
export const isTerminal = (id: string) => id.startsWith('@');

export function symbolOf(block: Pick<Block, 'level' | 'kind'>): ProcessSymbolName {
  if (block.level === 'stage') return block.kind as ProcessSymbolName;
  return EQUIPMENT[(block.level === 'operation' ? OPERATIONS[block.kind as OperationId].equipment[0] : block.kind) as EquipmentId].symbol;
}
/** The id in the document of an element of the drawing. */
export const documentId = (id: string) => id.replace(/^@/, '').replace(/\..*$/, '');
/** Where a stream of the whole drawing waits for its equipment. `.from`: the side where it starts. */
const waitingId = (stream: string, side: Side) => (side === 'to' ? terminalId(stream) : `${terminalId(stream)}.from`);
/** Joins two elements of the whole drawing. An end that waits is taken to the place where it is dropped. */
export function joinWhole(plant: Plant, from: DiagramEnd, to: DiagramEnd): { plant: Plant; id: string } {
  if (isTerminal(from.node) && isTerminal(to.node)) throw new PlantError('plant_no_block', 'streams', 'Take each stream to its equipment, one at a time.');
  const spot = (end: DiagramEnd): Spot => (plant.materials.some((m) => m.id === end.node) ? { material: end.node } : findBlock(plant, end.node)?.level === 'equipment' ? { block: end.node, port: end.port } : { block: end.node });
  for (const [end, side, target] of [[from, 'to', to], [to, 'from', from]] as const) if (isTerminal(end.node)) { const id = documentId(end.node); return { plant: sendWhole(plant, id, side, spot(target)), id }; }
  return connectWhole(plant, spot(from), spot(to));
}
export function endpointOf(plant: Plant, end: DiagramEnd): Endpoint {
  if (isTerminal(end.node)) return { boundary: end.node.slice(1) };
  if (plant.materials.some((m) => m.id === end.node)) return { material: end.node };
  return findBlock(plant, end.node)?.level === 'equipment' ? { block: end.node, port: end.port } : { block: end.node };
}
const endOf = (e: Endpoint, side: 'in' | 'out'): DiagramEnd => ('boundary' in e ? { node: terminalId(e.boundary), port: side } : 'material' in e ? { node: e.material, port: side } : { node: e.block, port: 'port' in e ? e.port : side });

/** Size of a block's drawing, to place it by its centre. */
export function blockSize(level: Block['level'], kind: string) {
  if (level !== 'equipment') return level === 'stage' ? STAGE : OPERATION;
  const { width, height } = PROCESS_SYMBOLS[EQUIPMENT[kind as EquipmentId].symbol as ProcessSymbolName];
  return { width, height };
}
export const flagSize = FLAG;
/** Every element of a level in columns, in the order of the flow. */
export function tidy(plant: Plant, level: string | null): Record<string, Point> {
  const { nodes, edges } = plantDiagram(plant, level, []);
  if (level === WHOLE) return Object.fromEntries(Object.entries(columnsOf(nodes, edges, new Set(plant.materials.filter((m) => m.role === 'product').map((m) => m.id)), 78, 130)).filter(([id]) => !isTerminal(id)).map(([id, p]) => [`${id}@${WHOLE}`, p]));
  const rank = flowRanks(nodes.map((n) => n.id), edges.map((e) => [e.from.node, e.to.node])), last = Math.max(0, ...rank.values());
  const ends = new Set([...plant.materials.filter((m) => m.role === 'product').map((m) => m.id), ...(level ? boundaryStreams(plant, level).leaving.map((s) => terminalId(s.id)) : [])]), out: Record<string, Point> = {};
  const columns = Array.from({ length: last + 1 }, (_, i) => nodes.filter((n) => (ends.has(n.id) ? last : rank.get(n.id)) === i).sort((a, b) => a.position[1] - b.position[1])).filter((c) => c.length);
  let x = 0;
  for (const column of columns) {
    const width = Math.max(...column.map((n) => n.width)), gap = 56; let y = 214 - (column.reduce((sum, n) => sum + n.height + gap, -gap)) / 2;
    for (const n of column) { out[isTerminal(n.id) ? `${n.id.slice(1)}@${level}` : n.id] = [Math.round(x + (width - n.width) / 2), Math.round(y)]; y += n.height + gap; }
    x += width + GAP + 10;
  }
  return out;
}
/** To the right of what is already in the level, on the same line. */
export function nextPosition(plant: Plant, parent: string | null): Point {
  const points = childrenOf(plant, parent).map((b) => at(plant.layout, b.id)).filter((p) => p !== undefined);
  if (!points.length) return [FLAG.width + GAP, 120];
  const last = points.reduce((a, b) => (b[0] > a[0] ? b : a));
  const level = childrenOf(plant, parent)[0].level;
  return [last[0] + { stage: STAGE.width + GAP, operation: OPERATION.width + GAP, equipment: 160 }[level], last[1]];
}
/** Moves the products that a new block would cover to its right. */
export function clearProducts(plant: Plant, id: string): Record<string, Point> {
  const [x, y] = plant.layout[id], out: Record<string, Point> = {};
  for (const m of plant.materials) { const p = at(plant.layout, m.id); if (m.role === 'product' && p && p[0] < x + STAGE.width + GAP && p[0] + FLAG.width > x && p[1] < y + STAGE.height && p[1] + FLAG.height > y) out[m.id] = [x + STAGE.width + GAP, p[1]]; }
  return out;
}
export function nextMaterialPosition(plant: Plant, role: 'raw_material' | 'product'): Point {
  const same = plant.materials.filter((m) => m.role === role).map((m) => at(plant.layout, m.id)).filter((p) => p !== undefined);
  if (same.length) { const low = same.reduce((a, b) => (b[1] > a[1] ? b : a)); return [low[0], low[1] + 100]; }
  const right = Math.max(400, ...childrenOf(plant, null).map((b) => (at(plant.layout, b.id)?.[0] ?? 0) + STAGE.width + GAP));
  return role === 'raw_material' ? [0, 181] : [right, 181];
}

/** Nodes in columns, in the order of the flow. `ends` go in the last one. */
function columnsOf(nodes: DiagramNode[], edges: DiagramEdge[], ends: Set<string>, gap: number, between: number): Record<string, Point> {
  const rank = flowRanks(nodes.map((n) => n.id), edges.map((e) => [e.from.node, e.to.node])), last = Math.max(0, ...rank.values()), out: Record<string, Point> = {}; let x = 0;
  for (let i = 0; i <= last; i++) {
    const column = nodes.filter((n) => (ends.has(n.id) ? last : rank.get(n.id)) === i); if (!column.length) continue;
    const width = Math.max(...column.map((n) => n.width)); let y = 214 - column.reduce((sum, n) => sum + n.height + gap, -gap) / 2;
    for (const n of column) { out[n.id] = [Math.round(x + (width - n.width) / 2), Math.round(y)]; y += n.height + gap; }
    x += width + between;
  }
  return out;
}
/** Places for the drawing of all the equipment: those that the person gave, and for the rest a free place beside what it joins. */
function placeWhole(plant: Plant, nodes: DiagramNode[], edges: DiagramEdge[]): DiagramNode[] {
  const kept = new Map(nodes.flatMap((n) => { const p = isTerminal(n.id) ? undefined : at(plant.layout, `${n.id}@${WHOLE}`); return p ? [[n.id, p] as const] : []; }));
  if (!kept.size) { const all = columnsOf(nodes, edges, new Set(plant.materials.filter((m) => m.role === 'product').map((m) => m.id)), 78, 130); return nodes.map((n) => ({ ...n, position: all[n.id] })); }
  const placed = nodes.filter((n) => kept.has(n.id)).map((n) => ({ ...n, position: kept.get(n.id)! })), done = new Map(placed.map((n) => [n.id, n])), left = nodes.filter((n) => !kept.has(n.id));
  while (left.length) {
    const beside = (n: DiagramNode) => { for (const e of edges) { if (e.to.node === n.id && done.has(e.from.node)) return { by: done.get(e.from.node)!, after: true }; if (e.from.node === n.id && done.has(e.to.node)) return { by: done.get(e.to.node)!, after: false }; } return null; };
    const n = left.find(beside) ?? left[0], next = beside(n), edge = [...done.values()].reduce((a, b) => (b.position[0] + b.width > a.position[0] + a.width ? b : a)), { by, after } = next ?? { by: edge, after: true };
    const position: Point = [after ? by.position[0] + by.width + 130 : by.position[0] - n.width - 130, Math.round(by.position[1] + (by.height - n.height) / 2)];
    const covers = () => [...done.values()].find((o) => position[0] < o.position[0] + o.width + 20 && position[0] + n.width + 20 > o.position[0] && position[1] < o.position[1] + o.height + 50 && position[1] + n.height + 50 > o.position[1]);
    for (let other = covers(); other; other = covers()) position[1] = other.position[1] + other.height + 56;
    done.set(n.id, { ...n, position }); left.splice(left.indexOf(n), 1);
  }
  return nodes.map((n) => done.get(n.id)!);
}
/** The place of everything in the drawing of the whole plant, to keep it still while something is added. */
export const placesOf = (nodes: DiagramNode[]): Record<string, Point> => Object.fromEntries(nodes.filter((n) => !isTerminal(n.id)).map((n) => [`${n.id}@${WHOLE}`, n.position]));
/** The names under the equipment and over the areas: no table covers them. */
export const namesOf = (nodes: DiagramNode[], areas: { name: string; x: number; y: number }[] = []) => [
  ...nodes.filter((n) => n.canEnter === false).map((n) => ({ x: n.position[0] + n.width / 2 - 62, y: n.position[1] + n.height, width: 124, height: 48 })),
  ...areas.map((a) => ({ x: a.x, y: a.y - 26, width: 26 + a.name.length * 9, height: 26 }))];
/** The part of the drawing that the equipment of each stage takes. */
export function stageAreas(plant: Plant, nodes: DiagramNode[]): { id: string; name: string; x: number; y: number; width: number; height: number }[] {
  return childrenOf(plant, null).flatMap((s) => {
    const own = nodes.filter((n) => pathTo(plant, n.id)[0]?.id === s.id && n.id !== s.id); if (!own.length) return [];
    const x = Math.min(...own.map((n) => n.position[0])) - 50, y = Math.min(...own.map((n) => n.position[1])) - 30;
    return [{ id: s.id, name: s.name, x, y, width: Math.max(...own.map((n) => n.position[0] + n.width)) + 50 - x, height: Math.max(...own.map((n) => n.position[1] + n.height)) + 58 - y }];
  });
}

export function plantDiagram(plant: Plant, level: string | null, findings: Finding[], values: (id: string) => MaterialValues | null = () => null, calculated = false, reading: { stream: (id: string) => string[] | undefined; equipment: (id: string) => string | null } | null = null): { nodes: DiagramNode[]; edges: DiagramEdge[] } {
  const nodes: DiagramNode[] = [], whole = level === WHOLE, streams = whole ? wholeStreams(plant) : [];
  const marks = (id: string) => findings.filter((f) => f.select === id && isPending(f));
  const mark = (id: string) => { const rows = marks(id); return rows.length ? <span className={styles.mark} data-severity={rows.some((f) => f.severity === 'wrong') ? 'wrong' : 'missing'} title={rows.map((f) => f.message).join('\n')}>{rows.length}</span> : null; };
  const flag = (id: string, name: string, detail: string, direction: 'in' | 'out', position: Point, canMark: string, spoken: string, matter?: ReactNode) => nodes.push({
    id, position, ...FLAG, label: spoken,
    ports: [{ id: direction, direction, side: direction === 'out' ? 'right' : 'left', x: direction === 'out' ? FLAG.width : 0, y: FLAG.height / 2, label: spoken, kind: 'material' }],
    content: <div className={styles.flag} data-direction={direction}><svg aria-hidden="true" viewBox={`0 0 ${FLAG.width} ${FLAG.height}`}><path d={direction === 'out' ? 'M1 1H138L159 33L138 65H1Z' : 'M1 33L22 1H159V65H22Z'} /></svg><strong>{name}</strong><small title={detail}>{detail}</small>{matter}{mark(canMark)}</div>,
  });
  // What the person declared. Only a current run makes something calculated.
  const basis = (b: Block) => (b.basis.type === 'assumed' ? 'Assumed' : calculated ? 'Calculated' : 'To calculate');
  const children = whole ? wholeBlocks(plant) : childrenOf(plant, level);
  const matterOf = (m: Material | undefined) => (m?.role === 'raw_material' && plant.substances.length ? <MaterialBar plant={plant} values={values(m.id)} /> : null);
  // The shares in words beside their colours, or what is wrong with them.
  const saidOf = (m: Material | undefined, otherwise: string) => { if (m?.role !== 'raw_material') return otherwise; const problem = compositionProblem(m.composition); return problem?.severity === 'wrong' ? problem.short : compositionText(plant, m) || otherwise; };
  // A calculated stream: how much leaves, and its colours.
  const amountOf = (v: MaterialValues | null, otherwise: string) => (v && v.total !== null && !reading ? `${number(v.total)} ${v.unit}` : otherwise), barOf = (v: MaterialValues | null) => (v ? <MaterialBar plant={plant} values={v} /> : null);
  const source = (s: Stream) => { const { from } = rootStream(plant, s); return 'material' in from ? plant.materials.find((m) => m.id === from.material) : undefined; };
  if (level === null || whole) for (const m of plant.materials) flag(m.id, m.name, m.role === 'product' ? amountOf(values(m.id), 'Leaves the plant') : saidOf(m, m.state ? `Raw material, ${STATES[m.state].toLowerCase()}` : 'Raw material'), m.role === 'product' ? 'in' : 'out', at(plant.layout, m.id) ?? [0, 0], m.id, `${m.role === 'product' ? 'Product' : 'Raw material'} ${m.name}`, m.role === 'product' ? barOf(values(m.id)) : matterOf(m));
  if (whole) for (const s of streams) for (const side of ['from', 'to'] as const) if (s.open[side]) {
    const b = findBlock(plant, (s[side] as { block: string }).block)!, id = waitingId(s.id, side), said = side === 'to' ? `Goes to ${b.name}` : `Comes from ${b.name}`;
    flag(id, `Stream ${s.name}`, said, 'out', [0, 0], '', `Stream ${s.name}. ${said}, not joined to its equipment yet`);
    const n = nodes.at(-1)!; n.fixed = true; n.ports = (['in', 'out'] as const).map((d) => ({ id: d, direction: d, side: d === 'in' ? 'left' : 'right', x: d === 'in' ? 0 : FLAG.width, y: FLAG.height / 2, label: (d === 'out') === (side === 'to') ? 'Drag it to the equipment' : `Stream ${s.name}`, kind: 'material' }));
  }
  if (level !== null && !whole) {
    const { entering, leaving } = boundaryStreams(plant, level), right = Math.max(420, ...children.map((b) => (at(plant.layout, b.id)?.[0] ?? 0) + (b.level === 'operation' ? OPERATION.width + GAP : 160)));
    entering.forEach((s, i) => flag(terminalId(s.id), `Stream ${streamName(plant, s)}`, saidOf(source(s), amountOf(values(rootStream(plant, s).id), 'Enters here')), 'out', at(plant.layout, `${s.id}@${level}`) ?? [0, 129 + i * 100], s.id, `Stream ${streamName(plant, s)}, enters`, matterOf(source(s)) ?? barOf(values(rootStream(plant, s).id))));
    leaving.forEach((s, i) => flag(terminalId(s.id), `Stream ${streamName(plant, s)}`, amountOf(values(rootStream(plant, s).id), 'Leaves here'), 'in', at(plant.layout, `${s.id}@${level}`) ?? [right, 129 + i * 100], s.id, `Stream ${streamName(plant, s)}, leaves`, barOf(values(rootStream(plant, s).id))));
  }
  for (const b of children) {
    const size = whole && b.level === 'stage' ? OPERATION : blockSize(b.level, b.kind), kind = kindsOf(b.level)[b.kind].label, position = at(plant.layout, b.id) ?? [190, 120];
    if (b.level === 'equipment') {
      const symbol = symbolOf(b), { anchors } = PROCESS_SYMBOLS[symbol] as { anchors: Record<string, { x: number; y: number; side: 'left' | 'right' | 'top' | 'bottom' }> };
      nodes.push({
        id: b.id, position, ...size, label: `${kind} ${b.name}`, canEnter: false,
        ports: offeredPorts(plant, b).map((p) => ({ id: p.id, direction: p.direction, ...anchors[p.anchor], label: `${p.label} (${p.direction === 'in' ? 'inlet' : 'outlet'}${p.kind === 'material' ? '' : `, ${p.kind}`})`, kind: p.kind })),
        content: <div className={styles.equipment} data-aside={equipmentPorts(b.kind).some((p) => p.anchor === 'bottom' && plant.streams.some((s) => [s.from, s.to].some((e) => 'port' in e && e.block === b.id && e.port === p.id)))}><ProcessSymbol name={symbol} /><div><strong>{b.name}{mark(b.id)}</strong><small>{reading?.equipment(b.id) ?? kind}</small></div></div>,
      });
      continue;
    }
    const inside = childrenOf(plant, b.id).length, parts = b.level === 'stage' ? (inside === 1 ? 'operation' : 'operations') : inside === 1 ? 'unit' : 'units';
    nodes.push({
      id: b.id, position, ...size, label: `${b.level === 'stage' ? 'Stage' : 'Operation'} ${b.name}`, canEnter: true,
      ports: [{ id: 'in', direction: 'in', side: 'left', x: 0, y: size.height / 2, label: 'Streams that enter', kind: 'material' }, { id: 'out', direction: 'out', side: 'right', x: size.width, y: size.height / 2, label: 'Streams that leave', kind: 'material' }],
      content: b.level === 'stage' && !whole
        ? <div className={styles.stage}><header><strong>{b.name}</strong>{b.name !== kind && <small>{kind}</small>}</header><ProcessSymbol name={symbolOf(b)} fit={62} /><footer><span>{inside ? `${inside} ${parts}` : 'Empty'}</span><span>{basis(b)}</span></footer>{mark(b.id)}</div>
        : <div className={styles.operation} data-empty={whole || undefined}><ProcessSymbol name={symbolOf(b)} fit={44} /><div><strong>{b.name}</strong>{b.name !== kind && <small>{kind}</small>}<small>{inside ? `${inside} ${parts}` : 'Empty'}, {basis(b).toLowerCase()}</small></div>{mark(b.id)}</div>,
    });
  }
  if (whole) {
    const end = (s: WholeStream, side: Side): DiagramEnd => { const e = s[side]; return s.open[side] ? { node: waitingId(s.id, side), port: side === 'to' ? 'in' : 'out' } : 'material' in e ? { node: e.material, port: side === 'from' ? 'out' : 'in' } : { node: e.block, port: e.port ?? (side === 'from' ? 'out' : 'in') }; };
    const kinds = wholeSpots(plant, 'from'), edges = streams.map((s): DiagramEdge => ({ id: s.id, from: end(s, 'from'), to: end(s, 'to'), label: s.name, spoken: `Stream ${s.name}`, kind: kinds.find((o) => sameSpot(o.spot, s.from))?.kind ?? 'material', note: reading?.stream(s.id) }));
    return { nodes: placeWhole(plant, nodes, edges), edges };
  }
  const edges = streamsIn(plant, level).map((s): DiagramEdge => {
    const from = s.from, port = 'port' in from ? equipmentPorts(findBlock(plant, from.block)!.kind).find((p) => p.id === from.port) : null;
    return { id: s.id, from: endOf(s.from, 'out'), to: endOf(s.to, 'in'), label: streamName(plant, s), spoken: `Stream ${streamName(plant, s)}`, kind: port?.kind ?? 'material', note: reading?.stream(rootStream(plant, s).id) };
  });
  return { nodes, edges };
}
