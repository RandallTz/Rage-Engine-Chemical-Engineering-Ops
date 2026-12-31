'use client';

/** One level of a hierarchical block diagram. The owner keeps the document; every gesture is a callback. */
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type DragEvent, type KeyboardEvent, type ReactNode } from 'react';
import {
  Background, BackgroundVariant, BaseEdge, ConnectionLineType, EdgeLabelRenderer, Handle, MarkerType, Position, ReactFlow,
  getSmoothStepPath, getViewportForBounds, useReactFlow, useStore, ViewportPortal,
  type Connection, type Edge, type EdgeChange, type EdgeProps, type Node, type NodeChange, type NodeProps, type ReactFlowInstance,
} from '@xyflow/react';
import '@xyflow/react/dist/base.css';
import styles from './blockDiagram.module.css';
import { around, corners, nearest, placeCards, type Point, type Rect } from './cards';
import { extent, returnPath, returns, type Return } from './returns';

export type DiagramSide = 'left' | 'right' | 'top' | 'bottom';
export type DiagramPort = {
  id: string; direction: 'in' | 'out'; side: DiagramSide;
  /** Position of the connection point inside the node, in pixels. */
  x: number; y: number;
  label: string;
  /** Free text used only for the colour: `data-kind` on the port. */
  kind?: string;
};
export type DiagramNode = {
  id: string; position: [number, number]; width: number; height: number; ports: DiagramPort[];
  /** Spoken name, also used by the keyboard focus. */
  label: string;
  /** The drawing. It fills the node; the module adds ports, focus and selection. */
  content: ReactNode;
  canEnter?: boolean; fixed?: boolean;
};
export type DiagramEnd = { node: string; port: string };
export type DiagramEdge = { id: string; from: DiagramEnd; to: DiagramEnd; label?: string; spoken?: string; kind?: string;
  /** Lines written above the label, for example the values of a stream. */
  note?: string[];
  /** Something of this size beside the line, in a free place, joined to it by a thread. */
  card?: { width: number; height: number; content: ReactNode } };
export type DiagramCrumb = { id: string | null; label: string };
export type BlockDiagramProps = {
  nodes: DiagramNode[]; edges: DiagramEdge[];
  /** From the outermost level to the current one. The last crumb is the level shown. */
  path: DiagramCrumb[];
  selection: readonly string[]; onSelect: (ids: string[]) => void;
  onMove?: (positions: Record<string, [number, number]>) => void;
  onConnect?: (from: DiagramEnd, to: DiagramEnd) => void;
  /** Null when the connection is admitted, otherwise the reason. */
  connectionProblem?: (from: DiagramEnd, to: DiagramEnd) => string | null;
  onRejected?: (reason: string) => void;
  onDelete?: (ids: string[]) => void;
  onEnter?: (id: string) => void; onLeave?: (id: string | null) => void;
  onUndo?: () => void; onRedo?: () => void;
  /** Receives what `setDiagramItem` stored in a drag, and where it was dropped. */
  onDropItem?: (item: string, position: [number, number]) => void;
  empty?: ReactNode; label: string;
  /** The page shows the path itself. */
  hidePath?: boolean;
  /** Pixels of the right side that a panel of the page covers: the selected node moves out from under it. */
  covered?: number;
  /** Pixels of the top that something of the page covers: the drawing is fitted below it. */
  headroom?: number;
  /** Height kept free at the bottom when it is fitted, for example for names under the lowest nodes. */
  footroom?: number;
  /** Parts of the drawing that no card covers, for example the names under the nodes. */
  reserved?: Rect[];
  /** The ground of the canvas. It moves and scales with the drawing; its colour is `--diagram-grid`. */
  ground?: { pattern: 'dots' | 'lines'; gap: number };
  /** Drawn under and over the diagram, with its position and scale. An element of `over` can take the pointer. */
  under?: (view: DiagramView) => ReactNode; over?: (view: DiagramView) => ReactNode;
  /** A click on a node, also on one that was already selected. */
  onActivate?: (id: string, byKey?: boolean) => void;
};

/** Drawing coordinates are at `x + zoom * drawing`, in pixels from the corner of the canvas. */
export type DiagramView = { x: number; y: number; zoom: number; pan: (dx: number, dy: number) => void; zoomAt: (factor: number, clientX: number, clientY: number) => void;
  /** Brings a part of the drawing into view. */ show: (part: { x: number; y: number; width: number; height: number }) => void;
  toDrawing: (clientX: number, clientY: number) => [number, number] };

const ITEM = 'application/x-block-diagram-item';
export function setDiagramItem(event: DragEvent, item: string) { event.dataTransfer.setData(ITEM, item); event.dataTransfer.effectAllowed = 'copy'; }

const POSITIONS: Record<DiagramSide, Position> = { left: Position.Left, right: Position.Right, top: Position.Top, bottom: Position.Bottom };
const PORT = 9;
type BlockNode = Node<{ block: DiagramNode }, 'block'>;
type LabelledEdge = Edge<{ kind?: string; note?: string[]; back?: Return }, 'stream'>;

function BlockView({ data }: NodeProps<BlockNode>) {
  const { block } = data;
  return (
    <>
      <div className={styles.content}>{block.content}</div>
      {block.ports.map((p) => (
        <Handle key={p.id} id={p.id} type={p.direction === 'out' ? 'source' : 'target'} position={POSITIONS[p.side]} title={p.label}
          className={styles.port} data-kind={p.kind} data-port={`${block.id}:${p.id}`} style={{ left: p.x, top: p.y, right: 'auto', bottom: 'auto', transform: 'translate(-50%, -50%)' }} />
      ))}
    </>
  );
}
function StreamView({ id, sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, label, markerEnd, data }: EdgeProps<LabelledEdge>) {
  const [path, labelX, labelY] = data?.back ? returnPath(sourceX, sourceY, targetX, targetY, data.back) : getSmoothStepPath({ sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, borderRadius: 3, offset: 22 });
  return <><BaseEdge id={id} path={path} markerEnd={markerEnd} label={label} labelX={labelX} labelY={labelY} labelShowBg labelBgPadding={[6, 3]} labelBgBorderRadius={2} interactionWidth={18} />
    {!!data?.note?.length && <EdgeLabelRenderer><div className={styles.note} style={{ transform: data.back ? `translate(-50%, 0) translate(${labelX}px, ${labelY + 12}px)` : `translate(-50%, -100%) translate(${labelX}px, ${labelY - 12}px)` }}>{data.note.map((line) => <span key={line}>{line}</span>)}</div></EdgeLabelRenderer>}</>;
}
const calm = () => typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;
const fitting = (covered: number, headroom = 0, footroom = 0) => ({ padding: { top: headroom ? `${headroom}px` as const : '7%' as const, bottom: footroom ? `${footroom}px` as const : '7%' as const, left: '5%', right: covered ? `${covered + 24}px` as const : '5%' as const }, }) as const;
/** The nodes and the lines below them are fitted as one box, never larger than their own size. */
function useFit(content: Rect | null, covered: number, headroom: number, footroom: number) {
  const flow = useReactFlow(), width = useStore((s) => s.width), height = useStore((s) => s.height);
  return useCallback((duration = 0) => {
    if (content && width && height) void flow.setViewport(getViewportForBounds(content, width, height, 0.2, 1, fitting(covered, headroom, footroom).padding), { duration });
  }, [flow, content, covered, headroom, footroom, width, height]);
}
/** While the whole drawing is in view it stays in view, whatever is added or however the window changes. */
function KeepInView({ nodes, content, lanes, selection, covered, still, start, fit }: { nodes: DiagramNode[]; content: Rect | null; lanes: number; selection: readonly string[]; covered: number; still: boolean; start: boolean; fit: (duration?: number) => void }) {
  const flow = useReactFlow(), width = useStore((s) => s.width), height = useStore((s) => s.height), last = useRef<{ width: number; height: number; covered: number; count: number; lanes: number; content: Rect | null } | null>(null);
  useLayoutEffect(() => {
    if (!width || !height || !still) return;
    const before = last.current; last.current = { width, height, covered, count: nodes.length, lanes, content }; if (!before) { if (start) fit(); return; }
    const room = before.width !== width || before.height !== height || before.covered > covered; // A panel that opens does not move the node just clicked.
    if ((!room && before.count === nodes.length && before.lanes === lanes) || !content) return;
    const { x, y, zoom } = flow.getViewport(), seen = (r: Rect | null, w: number, h: number, edge: number) => !r || (r.x * zoom + x >= edge && r.y * zoom + y >= edge && (r.x + r.width) * zoom + x <= w - edge && (r.y + r.height) * zoom + y <= h - edge);
    if (seen(before.content, before.width, before.height, -1) && (room || !seen(content, width - covered, height, 16))) fit(calm() ? 0 : 220);
  }, [nodes, content, lanes, width, height, covered, still, start, fit, flow]);
  const chosen = selection.length === 1 && covered && still ? nodes.find((n) => n.id === selection[0]) : undefined;
  useEffect(() => {
    if (!chosen) return;
    const timer = setTimeout(() => { // After a possible second click, which opens the node.
      const { x, y, zoom } = flow.getViewport(), hidden = (chosen.position[0] + chosen.width) * zoom + x - (width - covered - 32);
      if (hidden > 0 && width - covered > chosen.width * zoom) void flow.setViewport({ x: x - hidden, y, zoom }, { duration: calm() ? 0 : 200 });
    }, 420);
    return () => clearTimeout(timer);
  }, [chosen, covered, width, flow]);
  return null;
}
function Around({ under, over }: Pick<BlockDiagramProps, 'under' | 'over'>) {
  const flow = useReactFlow(), [x, y, zoom] = useStore((s) => s.transform), frame = useStore((s) => s.domNode);
  const view = useMemo<DiagramView>(() => ({ x, y, zoom,
    pan: (dx, dy) => { const v = flow.getViewport(); void flow.setViewport({ ...v, x: v.x + dx, y: v.y + dy }); },
    zoomAt: (factor, clientX, clientY) => { const v = flow.getViewport(), r = frame?.getBoundingClientRect(), next = Math.min(3, Math.max(0.2, v.zoom * factor)), px = clientX - (r?.left ?? 0), py = clientY - (r?.top ?? 0); void flow.setViewport({ zoom: next, x: px - (px - v.x) * next / v.zoom, y: py - (py - v.y) * next / v.zoom }); },
    show: (part) => { void flow.fitBounds(part, { padding: 0.06, duration: calm() ? 0 : 260 }); },
    toDrawing: (clientX, clientY) => { const p = flow.screenToFlowPosition({ x: clientX, y: clientY }); return [Math.round(p.x), Math.round(p.y)]; },
  }), [x, y, zoom, flow, frame]);
  return <>{under && <div className={styles.under}>{under(view)}</div>}{over && <div className={styles.over}>{over(view)}</div>}</>;
}
function View({ content, covered, headroom, footroom, ...rest }: Omit<Parameters<typeof KeepInView>[0], 'fit'> & { headroom: number; footroom: number }) {
  const fit = useFit(content, covered, headroom, footroom);
  return <><Tools fit={fit} /><KeepInView {...rest} content={content} covered={covered} fit={fit} /></>;
}
/** The path of each line and the point of its label, as `StreamView` draws them. */
function linePaths(nodes: DiagramNode[], edges: DiagramEdge[], back: Map<string, Return>): Map<string, [string, number, number]> {
  const byId = new Map(nodes.map((n) => [n.id, n])), end = (e: DiagramEnd) => { const n = byId.get(e.node), p = n?.ports.find((x) => x.id === e.port); return n && p && { x: n.position[0] + p.x, y: n.position[1] + p.y, side: POSITIONS[p.side] }; };
  return new Map(edges.flatMap((e) => {
    const a = end(e.from), b = end(e.to), lane = back.get(e.id); if (!a || !b) return [];
    const [path, x, y] = lane ? returnPath(a.x, a.y, b.x, b.y, lane) : getSmoothStepPath({ sourceX: a.x, sourceY: a.y, targetX: b.x, targetY: b.y, sourcePosition: a.side, targetPosition: b.side, borderRadius: 3, offset: 22 });
    return [[e.id, [path, x, y] as [string, number, number]]];
  }));
}
type PlacedCard = { id: string; at: Point; rect: Rect };
function cardPlaces(nodes: DiagramNode[], edges: DiagramEdge[], reserved: Rect[]): PlacedCard[] {
  if (!edges.some((e) => e.card)) return [];
  const lanes = returns(nodes, edges), paths = linePaths(nodes, edges, lanes), solid: Rect[] = [...nodes.map((n) => ({ x: n.position[0], y: n.position[1], width: n.width, height: n.height })), ...reserved];
  for (const e of edges) { const p = paths.get(e.id); if (!p) continue; const [, x, y] = p; solid.push({ x: x - 12, y: y - 10, width: 24, height: 20 }); if (e.note?.length) solid.push({ x: x - 44, y: lanes.has(e.id) ? y + 12 : y - 12 - 15 * e.note.length, width: 88, height: 15 * e.note.length }); }
  const wishes = edges.flatMap((e) => { const p = paths.get(e.id); return e.card && p ? [{ id: e.id, at: [p[1], p[2]] as Point, width: e.card.width, height: e.card.height }] : []; });
  const found = placeCards(wishes, solid, [...paths.values()].map(([d]) => corners(d)));
  return wishes.map((w) => ({ id: w.id, at: w.at, rect: found.get(w.id)! }));
}
/** The cards, with a thread to their lines. While something is dragged each card keeps its place beside its line. */
function Cards({ places, edges }: { places: PlacedCard[]; edges: DiagramEdge[] }) {
  return <ViewportPortal>{places.map(({ id, at, rect }) => { const [x, y] = nearest(rect, at); return <div key={id} className={styles.cards}>
    <svg aria-hidden="true"><line x1={at[0]} y1={at[1]} x2={x} y2={y} /></svg>
    <div className={styles.card} data-card={id} style={{ left: rect.x, top: rect.y, width: rect.width, height: rect.height }}>{edges.find((e) => e.id === id)?.card?.content}</div></div>; })}</ViewportPortal>;
}
const nodeTypes = { block: BlockView }, edgeTypes = { stream: StreamView };

function Tools({ fit }: { fit: (duration?: number) => void }) {
  const flow = useReactFlow(), zoom = useStore((s) => s.transform[2]);
  return (
    <div className={styles.tools} role="group" aria-label="View">
      <button type="button" onClick={() => void flow.zoomOut()} aria-label="Zoom out">−</button>
      <button type="button" className={styles.zoom} onClick={() => void flow.zoomTo(1)} aria-label={`Zoom ${Math.round(zoom * 100)} percent. Set to 100 percent`}>{Math.round(zoom * 100)}%</button>
      <button type="button" onClick={() => void flow.zoomIn()} aria-label="Zoom in">+</button>
      <button type="button" onClick={() => fit()}>Fit</button>
    </div>
  );
}

const NOTHING: Rect[] = [];
function Level(props: BlockDiagramProps) {
  const { nodes, edges, selection, onSelect, onMove, onConnect, connectionProblem, onRejected, onDropItem, empty, label, covered = 0, headroom = 0, footroom: names = 0, reserved = NOTHING, ground = { pattern: 'lines', gap: 24 }, onActivate } = props;
  const flow = useRef<ReactFlowInstance<BlockNode, LabelledEdge> | null>(null);
  const [dragged, setDragged] = useState<Record<string, [number, number]>>({});
  const [startFitted] = useState(nodes.length > 0);
  const chosen = useMemo(() => new Set(selection), [selection]);

  const shown = useMemo<BlockNode[]>(() => nodes.map((block) => {
    const [x, y] = Object.hasOwn(dragged, block.id) ? dragged[block.id] : block.position;
    return {
      id: block.id, type: 'block', position: { x, y }, data: { block }, width: block.width, height: block.height,
      measured: { width: block.width, height: block.height }, selected: chosen.has(block.id), draggable: !!onMove && !block.fixed, ariaLabel: block.label,
      handles: block.ports.map((p) => ({ id: p.id, type: p.direction === 'out' ? 'source' as const : 'target' as const, position: POSITIONS[p.side], x: p.x - PORT / 2, y: p.y - PORT / 2, width: PORT, height: PORT })),
    };
  }), [nodes, dragged, chosen, onMove]);
  // The search depends on the places and sizes only, not on what the cards say.
  const shape = edges.some((e) => e.card) ? JSON.stringify([nodes.map((n) => ({ ...n, content: null })), edges.map((e) => ({ ...e, card: e.card && { ...e.card, content: null } })), reserved]) : '';
  const settled = useMemo(() => (shape ? cardPlaces(...JSON.parse(shape) as Parameters<typeof cardPlaces>) : []), [shape]);
  const { back, content, footroom, cards } = useMemo(() => {
    const placed = nodes.map((n) => (Object.hasOwn(dragged, n.id) ? { ...n, position: dragged[n.id] } : n)), lanes = returns(placed, edges), all = placed.length ? extent(placed, lanes) : null;
    const under = all ? all.y + all.height - Math.max(...placed.map((n) => n.position[1] + n.height)) : 0; // The lanes can already leave room under the lowest names.
    const moved = settled.length && Object.keys(dragged).length ? linePaths(placed, edges, lanes) : null;
    const beside = !moved ? settled : settled.map((c) => { const p = moved.get(c.id); return p ? { ...c, at: [p[1], p[2]] as Point, rect: { ...c.rect, x: c.rect.x + p[1] - c.at[0], y: c.rect.y + p[2] - c.at[1] } } : c; });
    return { back: lanes, content: all && beside.length ? around([{ ...all, height: all.height + names }, ...beside.map((c) => c.rect)]) : all, footroom: beside.length || lanes.size && under >= names ? 8 : names, cards: beside };
  }, [nodes, edges, dragged, names, settled]);
  const drawn = useMemo<LabelledEdge[]>(() => edges.map((e) => ({
    id: e.id, type: 'stream', source: e.from.node, sourceHandle: e.from.port, target: e.to.node, targetHandle: e.to.port, label: e.label, data: { kind: e.kind, note: e.note, back: back.get(e.id) },
    selected: chosen.has(e.id), ariaLabel: e.spoken ?? e.label, className: `${styles.edge} ${e.kind ? `kind-${e.kind}` : ''}`,
    markerEnd: { type: MarkerType.ArrowClosed, width: 14, height: 14, color: chosen.has(e.id) ? 'var(--diagram-accent, #6ee7b7)' : 'var(--diagram-line, #9aa7b4)' },
  })), [edges, chosen, back]);

  // Nodes and edges report their selection separately within one gesture; the ref joins both reports.
  const pending = useRef<Set<string> | null>(null);
  const select = useCallback((changes: { id: string; selected: boolean }[]) => {
    if (!changes.length) return;
    const first = pending.current === null, next = pending.current ?? new Set(selection);
    for (const c of changes) if (c.selected) next.add(c.id); else next.delete(c.id);
    pending.current = next;
    if (first) queueMicrotask(() => { pending.current = null; onSelect([...next]); });
  }, [selection, onSelect]);
  const onNodesChange = useCallback((changes: NodeChange<BlockNode>[]) => {
    select(changes.filter((c) => c.type === 'select'));
    const moves = changes.filter((c) => c.type === 'position').filter((c) => c.position);
    if (!moves.length) return;
    const positions = Object.fromEntries(moves.map((c) => [c.id, [Math.round(c.position!.x), Math.round(c.position!.y)] as [number, number]]));
    if (moves.some((c) => c.dragging)) { setDragged(positions); return; }
    setDragged({});
    const before = new Map(nodes.map((n) => [n.id, n.position]));
    if (Object.entries(positions).some(([id, [x, y]]) => before.get(id)?.[0] !== x || before.get(id)?.[1] !== y)) onMove?.(positions);
  }, [select, nodes, onMove]);
  const onEdgesChange = useCallback((changes: EdgeChange<LabelledEdge>[]) => select(changes.filter((c) => c.type === 'select')), [select]);
  const ends = (c: Connection | LabelledEdge): [DiagramEnd, DiagramEnd] => [{ node: c.source, port: c.sourceHandle ?? '' }, { node: c.target, port: c.targetHandle ?? '' }];

  return (
    <ReactFlow<BlockNode, LabelledEdge>
      nodes={shown} edges={drawn} nodeTypes={nodeTypes} edgeTypes={edgeTypes} aria-label={label}
      onInit={(instance) => { flow.current = instance; }} onNodesChange={onNodesChange} onEdgesChange={onEdgesChange}
      onConnect={(c) => { const [a, b] = ends(c); const problem = connectionProblem?.(a, b); if (problem) onRejected?.(problem); else onConnect?.(a, b); }}
      onNodeClick={(_, node) => onActivate?.(node.id)}
      onNodeDoubleClick={(_, node) => { if (node.data.block.canEnter) props.onEnter?.(node.id); }}
      onDragOver={(e) => { if (e.dataTransfer.types.includes(ITEM)) { e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; } }}
      onDrop={(e) => { const item = e.dataTransfer.getData(ITEM); if (!item || !flow.current) return; e.preventDefault(); const p = flow.current.screenToFlowPosition({ x: e.clientX, y: e.clientY }); onDropItem?.(item, [Math.round(p.x), Math.round(p.y)]); }}
      nodesConnectable={!!onConnect} nodesDraggable={!!onMove} deleteKeyCode={null} zoomOnDoubleClick={false} connectionRadius={26} connectionLineType={ConnectionLineType.SmoothStep}
      minZoom={0.2} maxZoom={3} multiSelectionKeyCode={['Control', 'Meta', 'Shift']} selectionKeyCode="Shift" elevateNodesOnSelect={false} selectNodesOnDrag={false}
    >
      <Background variant={ground.pattern === 'dots' ? BackgroundVariant.Dots : BackgroundVariant.Lines} gap={ground.gap} size={ground.pattern === 'dots' ? 2.6 : undefined} color="var(--diagram-grid, #1b2027)" />
      {(props.under || props.over) && <Around under={props.under} over={props.over} />}
      {cards.length > 0 && <Cards places={cards} edges={edges} />}
      <View nodes={nodes} content={content} lanes={back.size + cards.length} selection={selection} covered={covered} headroom={headroom} footroom={footroom} still={!Object.keys(dragged).length} start={startFitted} />
      {!nodes.length && empty && <div className={styles.empty}>{empty}</div>}
    </ReactFlow>
  );
}

export function BlockDiagram(props: BlockDiagramProps) {
  const { path, selection, nodes, edges, onSelect, onDelete, onEnter, onLeave, onUndo, onRedo, label } = props;
  const frame = useRef<HTMLDivElement>(null), level = path.map((c) => c.id ?? '').join('/'), previous = useRef(level);
  useEffect(() => { if (previous.current !== level) { previous.current = level; frame.current?.focus({ preventScroll: true }); } }, [level]);
  function onKeyDown(e: KeyboardEvent) {
    if ((e.target as HTMLElement).closest('input, textarea, select, button')) return;
    const command = e.ctrlKey || e.metaKey, key = e.key.toLowerCase();
    const run = (action?: () => void) => { if (action) { e.preventDefault(); e.stopPropagation(); action(); } };
    if (command && key === 'z') run(e.shiftKey ? onRedo : onUndo);
    else if (command && key === 'y') run(onRedo);
    else if (command && key === 'a') run(() => onSelect([...nodes, ...edges].map((row) => row.id)));
    else if (e.key === 'Delete' || e.key === 'Backspace') { if (selection.length) run(onDelete && (() => { onDelete([...selection]); frame.current?.focus({ preventScroll: true }); })); }
    else if (e.key === 'Enter' && selection.length === 1 && nodes.some((n) => n.id === selection[0])) run(nodes.find((n) => n.id === selection[0])!.canEnter ? onEnter && (() => onEnter(selection[0])) : props.onActivate && (() => props.onActivate!(selection[0], true)));
    else if (e.altKey && e.key === 'ArrowUp' && path.length > 1) run(onLeave && (() => onLeave(path[path.length - 2].id)));
  }
  return (
    <div className={styles.frame} ref={frame} tabIndex={-1} onKeyDownCapture={onKeyDown} role="group" aria-label={label}>
      {!props.hidePath && <nav className={styles.path} aria-label="Level">
        {path.map((c, i) => i === path.length - 1
          ? <span key={c.id ?? ''} aria-current="location">{c.label}</span>
          : <button key={c.id ?? ''} type="button" onClick={() => onLeave?.(c.id)}>{c.label}</button>)}
      </nav>}
      <div className={styles.canvas} style={{ '--port': `${PORT}px` } as CSSProperties}>
        <Level key={level} {...props} />
      </div>
    </div>
  );
}
