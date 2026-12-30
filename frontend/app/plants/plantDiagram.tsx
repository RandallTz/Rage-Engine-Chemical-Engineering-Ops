/** Draws one level of a plant with the block-diagram and process-symbols modules. Presentation only. */
import type { DiagramEdge, DiagramEnd, DiagramNode } from '../../modules/block-diagram';
import { PROCESS_SYMBOLS, ProcessSymbol, type ProcessSymbolName } from '../../modules/process-symbols';
import { EQUIPMENT, equipmentPorts, kindsOf, STATES, type EquipmentId, type OperationId, OPERATIONS } from './document/kinds';
import { boundaryStreams, childrenOf, findBlock, streamName, streamsIn, type Point } from './document/edit';
import { at, type Block, type Endpoint, type Plant } from './document/contract';
import { isPending, type Finding } from './document/checks';
import styles from './plants.module.css';

const STAGE = { width: 176, height: 84 }, OPERATION = { width: 164, height: 72 }, FLAG = { width: 136, height: 42 }, GAP = 54;
/** A stream of the level above, drawn as a terminal in this level. */
export const terminalId = (stream: string) => `@${stream}`;
export const isTerminal = (id: string) => id.startsWith('@');

export function symbolOf(block: Pick<Block, 'level' | 'kind'>): ProcessSymbolName {
  if (block.level === 'stage') return block.kind as ProcessSymbolName;
  return EQUIPMENT[(block.level === 'operation' ? OPERATIONS[block.kind as OperationId].equipment[0] : block.kind) as EquipmentId].symbol;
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
/** To the right of what is already in the level, on the same line. */
export function nextPosition(plant: Plant, parent: string | null): Point {
  const points = childrenOf(plant, parent).map((b) => at(plant.layout, b.id)).filter((p) => p !== undefined);
  if (!points.length) return [FLAG.width + GAP, 120];
  const last = points.reduce((a, b) => (b[0] > a[0] ? b : a));
  const level = childrenOf(plant, parent)[0].level;
  return [last[0] + { stage: STAGE.width + GAP, operation: OPERATION.width + GAP, equipment: 160 }[level], last[1]];
}
export function nextMaterialPosition(plant: Plant, role: 'raw_material' | 'product'): Point {
  const same = plant.materials.filter((m) => m.role === role).map((m) => at(plant.layout, m.id)).filter((p) => p !== undefined);
  if (same.length) { const low = same.reduce((a, b) => (b[1] > a[1] ? b : a)); return [low[0], low[1] + 80]; }
  const right = Math.max(400, ...childrenOf(plant, null).map((b) => (at(plant.layout, b.id)?.[0] ?? 0) + STAGE.width + GAP));
  return role === 'raw_material' ? [0, 141] : [right, 141];
}

export function plantDiagram(plant: Plant, level: string | null, findings: Finding[]): { nodes: DiagramNode[]; edges: DiagramEdge[] } {
  const nodes: DiagramNode[] = [];
  const marks = (id: string) => findings.filter((f) => f.select === id && isPending(f));
  const mark = (id: string) => { const rows = marks(id); return rows.length ? <span className={styles.mark} data-severity={rows.some((f) => f.severity === 'wrong') ? 'wrong' : 'missing'} title={rows.map((f) => f.message).join('\n')} /> : null; };
  const flag = (id: string, name: string, detail: string, direction: 'in' | 'out', position: Point, canMark: string, spoken: string) => nodes.push({
    id, position, ...FLAG, label: spoken,
    ports: [{ id: direction, direction, side: direction === 'out' ? 'right' : 'left', x: direction === 'out' ? FLAG.width : 0, y: FLAG.height / 2, label: spoken, kind: 'material' }],
    content: <div className={styles.flag} data-direction={direction}><svg aria-hidden="true" viewBox={`0 0 ${FLAG.width} ${FLAG.height}`}><path d={direction === 'out' ? 'M1 1H118L135 21L118 41H1Z' : 'M1 21L18 1H135V41H18Z'} /></svg><strong>{name}</strong><small>{detail}</small>{mark(canMark)}</div>,
  });
  const children = childrenOf(plant, level);
  if (level === null) for (const m of plant.materials) flag(m.id, m.name, m.role === 'product' ? 'Leaves the plant' : m.state ? `Raw material, ${STATES[m.state].toLowerCase()}` : 'Raw material', m.role === 'product' ? 'in' : 'out', at(plant.layout, m.id) ?? [0, 0], m.id, `${m.role === 'product' ? 'Product' : 'Raw material'} ${m.name}`);
  else {
    const { entering, leaving } = boundaryStreams(plant, level), right = Math.max(420, ...children.map((b) => (at(plant.layout, b.id)?.[0] ?? 0) + (b.level === 'operation' ? OPERATION.width + GAP : 160)));
    entering.forEach((s, i) => flag(terminalId(s.id), `Stream ${streamName(plant, s)}`, 'Enters here', 'out', at(plant.layout, `${s.id}@${level}`) ?? [0, 135 + i * 80], s.id, `Stream ${streamName(plant, s)}, enters`));
    leaving.forEach((s, i) => flag(terminalId(s.id), `Stream ${streamName(plant, s)}`, 'Leaves here', 'in', at(plant.layout, `${s.id}@${level}`) ?? [right, 135 + i * 80], s.id, `Stream ${streamName(plant, s)}, leaves`));
  }
  for (const b of children) {
    const size = blockSize(b.level, b.kind), kind = kindsOf(b.level)[b.kind].label, position = at(plant.layout, b.id) ?? [190, 120];
    if (b.level === 'equipment') {
      const symbol = symbolOf(b), { anchors } = PROCESS_SYMBOLS[symbol] as { anchors: Record<string, { x: number; y: number; side: 'left' | 'right' | 'top' | 'bottom' }> };
      nodes.push({
        id: b.id, position, ...size, label: `${kind} ${b.name}`, canEnter: false,
        ports: equipmentPorts(b.kind).map((p) => ({ id: p.id, direction: p.direction, ...anchors[p.anchor], label: `${p.label} (${p.direction === 'in' ? 'inlet' : 'outlet'}${p.kind === 'material' ? '' : `, ${p.kind}`})`, kind: p.kind })),
        content: <div className={styles.equipment} data-aside={equipmentPorts(b.kind).some((p) => p.anchor === 'bottom' && plant.streams.some((s) => [s.from, s.to].some((e) => 'port' in e && e.block === b.id && e.port === p.id)))}><ProcessSymbol name={symbol} /><div><strong>{b.name}{mark(b.id)}</strong><small>{kind}</small></div></div>,
      });
      continue;
    }
    const inside = childrenOf(plant, b.id).length, parts = b.level === 'stage' ? (inside === 1 ? 'operation' : 'operations') : inside === 1 ? 'unit' : 'units';
    nodes.push({
      id: b.id, position, ...size, label: `${b.level === 'stage' ? 'Stage' : 'Operation'} ${b.name}`, canEnter: true,
      ports: [{ id: 'in', direction: 'in', side: 'left', x: 0, y: size.height / 2, label: 'Streams that enter', kind: 'material' }, { id: 'out', direction: 'out', side: 'right', x: size.width, y: size.height / 2, label: 'Streams that leave', kind: 'material' }],
      content: <div className={styles.block} data-level={b.level} data-purpose={b.level === 'stage' ? b.kind : undefined}>
        <ProcessSymbol name={symbolOf(b)} fit={30} /><div><strong>{b.name}</strong><small>{b.name === kind ? '' : kind}</small></div>
        <footer><span data-basis={b.basis.type}>{b.basis.type === 'assumed' ? 'Assumed' : 'Calculated'}</span><span>{inside ? `${inside} ${parts}` : 'Empty'}</span></footer>{mark(b.id)}</div>,
    });
  }
  const edges = streamsIn(plant, level).map((s): DiagramEdge => {
    const from = s.from, port = 'port' in from ? equipmentPorts(findBlock(plant, from.block)!.kind).find((p) => p.id === from.port) : null;
    return { id: s.id, from: endOf(s.from, 'out'), to: endOf(s.to, 'in'), label: streamName(plant, s), spoken: `Stream ${streamName(plant, s)}`, kind: port?.kind ?? 'material' };
  });
  return { nodes, edges };
}
