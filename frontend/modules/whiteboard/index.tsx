'use client';
/** Draw, write and put pictures on sheets that lie over a drawing of the page. The page keeps the board; every gesture is a callback. */
import { memo, useCallback, useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent, type ReactNode } from 'react';
import { addSheet, boundsOf, INKS, LIMITS, LINE, markAt, moved, newId, PAPERS, pathOf, raise, removeSheet, resized, simplified, straight, touches, updateSheet, type Board, type Mark, type PaperId, type Point, type Rect, type Sheet } from './board';
import { loadImage } from './storage';
import styles from './whiteboard.module.css';

export * from './board';
export * from './storage';

/** The class that gives the paper of `data-paper` to an element of the page. */
export const paperClass: string = styles.paper;

/** Where the drawing of the page is, and how to move it. `x`, `y` and `zoom` place drawing coordinates in pixels. */
export type BoardView = { x: number; y: number; zoom: number; pan: (dx: number, dy: number) => void; zoomAt: (factor: number, clientX: number, clientY: number) => void };
export type Tool = 'select' | 'hand' | 'pen' | 'marker' | 'line' | 'arrow' | 'box' | 'text' | 'eraser';
export type Pencil = { tool: Tool; color: string; size: 0 | 1 | 2 };
export const FIRST_PENCIL: Pencil = { tool: 'pen', color: INKS[0][0], size: 0 };
const WIDTHS = { pen: [2.5, 5, 10], line: [2, 4, 8], marker: [14, 24, 40], text: [18, 30, 52] } as const;

const urls = new Map<string, Promise<string | null>>();
/** The address of a kept picture, read once. */
const urlOf = (id: string) => { let u = urls.get(id); if (!u) { u = loadImage(id).then((b) => (b ? URL.createObjectURL(b) : null), () => null); void u.then((x) => { if (x === null) urls.delete(id); }); urls.set(id, u); } return u; };
function PictureView({ mark }: { mark: Extract<Mark, { type: 'picture' }> }) {
  const [url, setUrl] = useState<{ id: string; at: string | null } | null>(null), [x, y] = mark.at, [width, height] = mark.size;
  useEffect(() => { let on = true; void urlOf(mark.image).then((at) => { if (on) setUrl({ id: mark.image, at }); }); return () => { on = false; }; }, [mark.image]);
  if (url?.id === mark.image && url.at) return <image href={url.at} x={x} y={y} width={width} height={height} preserveAspectRatio="none" />;
  return <g><rect x={x} y={y} width={width} height={height} className={styles.gone} />{url && <text x={x + 8} y={y + 20} fontSize={13}>Picture not found</text>}</g>;
}
const MarkView = memo(function MarkView({ mark: m }: { mark: Mark }) {
  if (m.type === 'picture') return <PictureView mark={m} />;
  if (m.type === 'text') return <text x={m.at[0]} fontSize={m.size} fill={m.color} className={styles.text}>{m.text.split('\n').map((row, i) => <tspan key={i} x={m.at[0]} y={m.at[1] + m.size * (LINE * i + 0.98)}>{row || ' '}</tspan>)}</text>;
  if ('points' in m) return <path d={pathOf(m.points)} fill="none" stroke={m.color} strokeWidth={m.width} strokeLinecap="round" strokeLinejoin="round" className={m.type === 'marker' ? styles.marker : undefined} />;
  if (m.type === 'box') { const r = boundsOf(m); return <rect {...r} fill="none" stroke={m.color} strokeWidth={m.width} />; }
  const [x1, y1] = m.from, [x2, y2] = m.to, a = Math.atan2(y2 - y1, x2 - x1), h = 7 + m.width * 2.4, wing = (t: number) => `${x2 - h * Math.cos(a + t)} ${y2 - h * Math.sin(a + t)}`;
  return <path d={`M${x1} ${y1}L${x2} ${y2}${m.type === 'arrow' ? `M${wing(0.46)}L${x2} ${y2}L${wing(-0.46)}` : ''}`} fill="none" stroke={m.color} strokeWidth={m.width} strokeLinecap="round" strokeLinejoin="round" />;
});
const NAMES: Record<Mark['type'], string> = { pen: 'Line drawn by hand', marker: 'Highlight', line: 'Straight line', arrow: 'Arrow', box: 'Box', text: 'Text', picture: 'Picture' };
const nameOf = (m: Mark) => (m.type === 'text' ? `Text: ${m.text}` : m.type === 'picture' && m.name ? `Picture: ${m.name}` : NAMES[m.type]);

/** The marks of one sheet, to look at. */
export const SheetMarks = memo(function SheetMarks({ sheet, page, view, without }: { sheet: Sheet; page: string; view: Pick<BoardView, 'x' | 'y' | 'zoom'>; without?: string | null }) {
  return <svg className={styles.layer} data-sheet={sheet.id} aria-hidden="true"><g transform={`translate(${view.x} ${view.y}) scale(${view.zoom})`}>{sheet.marks.map((m) => (m.page === page && m.id !== without ? <MarkView key={m.id} mark={m} /> : null))}</g></svg>;
});

type Writing = { id: string | null; at: Point; text: string; size: number; color: string };
type Gesture = { kind: 'draw' | 'size'; mark: Mark; moved: boolean } | { kind: 'move'; mark: Mark; first: Point; moved: boolean } | { kind: 'pan'; last: Point } | { kind: 'erase'; group: string };
/** The sheet in front: it takes the pointer and the keys. */
export function Whiteboard({ sheet, page, view, pencil, onPencil, selected, onSelect, onPut, onDrop }: {
  sheet: Sheet; page: string; view: BoardView; pencil: Pencil; onPencil: (p: Pencil) => void; selected: string | null; onSelect: (id: string | null) => void;
  onPut: (mark: Mark, group?: string) => void; onDrop: (ids: string[], group?: string) => void;
}) {
  const surface = useRef<HTMLDivElement>(null), gesture = useRef<Gesture | null>(null), latest = useRef(view), leaving = useRef(false);
  const [live, setLive] = useState<Mark | null>(null), [writing, setWriting] = useState<Writing | null>(null), { tool } = pencil;
  useLayoutEffect(() => { latest.current = view; }, [view]);
  useEffect(() => { // The wheel moves the drawing of the page, as when no sheet is in front.
    const el = surface.current!, onWheel = (e: WheelEvent) => { e.preventDefault(); latest.current.zoomAt(2 ** (-e.deltaY * (e.deltaMode === 1 ? 0.05 : e.deltaMode ? 1 : 0.002)), e.clientX, e.clientY); };
    el.addEventListener('wheel', onWheel, { passive: false }); return () => el.removeEventListener('wheel', onWheel);
  }, []);
  const place = (e: { clientX: number; clientY: number }): Point => { const r = surface.current!.getBoundingClientRect(); return [Math.round(((e.clientX - r.left - view.x) / view.zoom) * 10) / 10, Math.round(((e.clientY - r.top - view.y) / view.zoom) * 10) / 10]; };
  const reach = 7 / view.zoom, chosen = live && live.id === selected ? live : sheet.marks.find((m) => m.id === selected && m.page === page) ?? null;
  const erase = (p: Point, group: string) => { const under = sheet.marks.filter((m) => m.page === page && touches(m, p, reach)).map((m) => m.id); if (under.length) onDrop(under, group); };

  function down(e: PointerEvent) {
    if (writing || gesture.current || (e.target as HTMLElement).closest('textarea')) return;
    const pan = e.button === 1 || tool === 'hand'; if (!pan && e.button !== 0) return;
    if (pan) e.preventDefault(); // The middle button does not start the scrolling of the browser.
    surface.current!.setPointerCapture(e.pointerId); const p = place(e);
    if (pan) { gesture.current = { kind: 'pan', last: [e.clientX, e.clientY] }; return; }
    if ((e.target as Element).closest('[data-corner]') && chosen) { gesture.current = { kind: 'size', mark: chosen, moved: false }; return; }
    if (tool === 'select') { const m = markAt(sheet, page, p, reach); onSelect(m?.id ?? null); if (m) gesture.current = { kind: 'move', mark: m, first: p, moved: false }; return; }
    if (tool === 'eraser') { const group = `erase:${newId()}`; gesture.current = { kind: 'erase', group }; erase(p, group); return; }
    onSelect(null); if (tool === 'text') return; // It is written when the button goes up.
    const base = { id: newId(), page, color: pencil.color }, mark: Mark = tool === 'pen' || tool === 'marker' ? { ...base, type: tool, points: [p], width: WIDTHS[tool][pencil.size] } : { ...base, type: tool as 'line', from: p, to: p, width: WIDTHS.line[pencil.size] };
    gesture.current = { kind: 'draw', mark, moved: 'points' in mark }; setLive(mark);
  }
  function move(e: PointerEvent) {
    const g = gesture.current; if (!g) return;
    if (g.kind === 'pan') { view.pan(e.clientX - g.last[0], e.clientY - g.last[1]); g.last = [e.clientX, e.clientY]; return; }
    const p = place(e); if (g.kind === 'erase') { erase(p, g.group); return; }
    if (g.kind === 'move') { if (!g.moved && Math.hypot(p[0] - g.first[0], p[1] - g.first[1]) * view.zoom < 3) return; g.moved = true; setLive(moved(g.mark, p[0] - g.first[0], p[1] - g.first[1])); return; }
    if (g.kind === 'size') { g.moved = true; setLive(resized(g.mark, p)); return; }
    if ('points' in g.mark) {
      if (e.shiftKey) g.mark = { ...g.mark, points: [g.mark.points[0], straight(g.mark.points[0], p)] };
      else { const steps = e.nativeEvent.getCoalescedEvents?.() ?? [], more = (steps.length ? steps : [e]).map(place); if (g.mark.points.length < LIMITS.points * 5) g.mark = { ...g.mark, points: [...g.mark.points, ...more] }; }
    } else if ('from' in g.mark) { g.moved = true; g.mark = { ...g.mark, to: e.shiftKey && g.mark.type !== 'box' ? straight(g.mark.from, p) : p }; }
    setLive(g.mark);
  }
  function up(e: PointerEvent) {
    const g = gesture.current; gesture.current = null;
    if (!g) { if (tool === 'text' && !writing && e.button === 0) { const p = place(e), m = markAt(sheet, page, p, reach); write(m?.type === 'text' ? m : null, p); } return; }
    if (g.kind === 'pan' || g.kind === 'erase') return;
    const p = place(e); setLive(null); if (!g.moved) return;
    if (g.kind === 'move') onPut(moved(g.mark, p[0] - g.first[0], p[1] - g.first[1]));
    else if (g.kind === 'size') onPut(resized(g.mark, p));
    else if ('points' in g.mark) { let reach = 0.35 / view.zoom, points = simplified(g.mark.points, reach); while (points.length > LIMITS.points) points = simplified(points, reach *= 2); onPut({ ...g.mark, points }); }
    else if ('from' in g.mark && Math.hypot(g.mark.to[0] - g.mark.from[0], g.mark.to[1] - g.mark.from[1]) * view.zoom > 4) onPut(g.mark);
  }
  const cancel = () => { gesture.current = null; setLive(null); };
  function write(m: Extract<Mark, { type: 'text' }> | null, at: Point) { leaving.current = false; onSelect(null); const size = WIDTHS.text[pencil.size]; setWriting(m ? { id: m.id, at: m.at, text: m.text, size: m.size, color: m.color } : { id: null, at: [at[0], at[1] - size * 0.6], text: '', size, color: pencil.color }); }
  function written(keep: boolean) {
    if (!writing || leaving.current) return; leaving.current = true; setWriting(null);
    const text = writing.text.trimEnd(); if (!keep) return;
    if (!text.trim()) { if (writing.id) onDrop([writing.id]); return; }
    const id = writing.id ?? newId(); onPut({ id, page, type: 'text', at: writing.at, text, size: writing.size, color: writing.color }); onPencil({ ...pencil, tool: 'select' }); onSelect(id); surface.current?.focus({ preventScroll: true });
  }
  function keys(e: KeyboardEvent) {
    if ((e.target as HTMLElement).closest('textarea') || e.ctrlKey || e.metaKey) return;
    const step = e.shiftKey ? 10 : 1, by = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[e.key];
    if (chosen && by) onPut(moved(chosen, by[0], by[1]), `move:${chosen.id}`);
    else if (chosen && (e.key === 'Delete' || e.key === 'Backspace')) { onDrop([chosen.id]); onSelect(null); surface.current?.focus({ preventScroll: true }); }
    else if (chosen && e.key === 'Enter' && chosen.type === 'text') write(chosen, chosen.at);
    else if (e.key === 'Escape' && (gesture.current || chosen || tool !== 'select')) { if (gesture.current) cancel(); else if (chosen) onSelect(null); else onPencil({ ...pencil, tool: 'select' }); }
    else return;
    e.preventDefault(); e.stopPropagation();
  }
  const frame = chosen && !writing ? boundsOf(chosen) : null, pad = 6 / view.zoom, corner = 11 / view.zoom;
  return (
    <div ref={surface} className={styles.surface} data-tool={tool} tabIndex={0} role="group" aria-label={`${sheet.name}, to draw on`} onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={cancel} onKeyDown={keys}
      onDoubleClick={(e) => { if (tool !== 'select') return; const p = place(e), m = markAt(sheet, page, p, reach); if (m?.type === 'text') write(m, p); }}>
      <svg className={styles.layer} data-sheet={sheet.id}><g transform={`translate(${view.x} ${view.y}) scale(${view.zoom})`}>
        {sheet.marks.map((m) => (m.page !== page || m.id === writing?.id || m.id === live?.id ? null : tool === 'select' ? <g key={m.id} tabIndex={0} role="img" aria-label={nameOf(m)} className={styles.mark} onFocus={() => onSelect(m.id)}><MarkView mark={m} /></g> : <MarkView key={m.id} mark={m} />))}
        {live && <MarkView mark={live} />}
        {frame && <g className={styles.frame}><rect x={frame.x - pad} y={frame.y - pad} width={frame.width + pad * 2} height={frame.height + pad * 2} strokeWidth={1.5 / view.zoom} strokeDasharray={`${5 / view.zoom} ${4 / view.zoom}`} /><rect data-corner x={frame.x + frame.width + pad - corner / 2} y={frame.y + frame.height + pad - corner / 2} width={corner} height={corner} strokeWidth={1.5 / view.zoom} /></g>}
      </g></svg>
      {writing && <textarea className={styles.writing} aria-label="Text" autoFocus spellCheck={false} maxLength={LIMITS.text} value={writing.text} rows={writing.text.split('\n').length} onChange={(e) => setWriting({ ...writing, text: e.target.value })} onBlur={() => written(true)} onKeyDown={(e) => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); written(false); surface.current?.focus({ preventScroll: true }); } else if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); written(true); } }}
        style={{ left: view.x + writing.at[0] * view.zoom, top: view.y + writing.at[1] * view.zoom, fontSize: writing.size * view.zoom, lineHeight: LINE, color: writing.color, width: `${Math.max(8, ...writing.text.split('\n').map((r) => r.length + 2))}ch` }} />}
    </div>
  );
}

const ICONS: Record<Tool | 'picture', string> = {
  select: 'M5 3L19 12L12.5 13.5L9.5 20Z', hand: 'M12 3V21M3 12H21M12 3L9.5 5.5M12 3L14.5 5.5M12 21L9.5 18.5M12 21L14.5 18.5M3 12L5.5 9.5M3 12L5.5 14.5M21 12L18.5 9.5M21 12L18.5 14.5',
  pen: 'M4 20L5.5 15L16 4.5L19.5 8L9 18.5ZM13.5 7L17 10.5', marker: 'M8 14L15 4L20 8L12.5 17L8.5 17.5ZM3 21H13', line: 'M4 20L20 4', arrow: 'M4 20L20 4M11 4H20V13', box: 'M4 6H20V18H4Z', text: 'M5 5H19M12 5V20M9 20H15', eraser: 'M8 20L3.5 15.5L14 5L20 11L11 20ZM8.5 10.5L14.5 16.5M8 20H21', picture: 'M3 5H21V19H3ZM3 16L9 10.5L14 15L17 12.5L21 16M15.5 9H16.5',
};
const TOOLS: [Tool, string][] = [['select', 'Select'], ['hand', 'Move view'], ['pen', 'Pen'], ['marker', 'Highlighter'], ['line', 'Line'], ['arrow', 'Arrow'], ['box', 'Box'], ['text', 'Text'], ['eraser', 'Eraser']];
const Icon = ({ name }: { name: keyof typeof ICONS }) => <svg viewBox="0 0 24 24" aria-hidden="true"><path d={ICONS[name]} /></svg>;
/** What can be put on the sheet in front. */
export function BoardTools({ pencil, onPencil, onPictures }: { pencil: Pencil; onPencil: (p: Pencil) => void; onPictures: (files: File[]) => void }) {
  const file = useRef<HTMLInputElement>(null);
  return (
    <div className={styles.tools}>
      <div className={styles.toolGrid} role="group" aria-label="Tools">{TOOLS.map(([id, label]) => <button key={id} type="button" aria-pressed={pencil.tool === id} onClick={() => onPencil({ ...pencil, tool: id })}><Icon name={id} /><span>{label}</span></button>)}
        <button type="button" onClick={() => file.current?.click()}><Icon name="picture" /><span>Picture</span></button></div>
      <input ref={file} type="file" accept="image/*" multiple hidden aria-label="Picture file" onChange={(e) => { onPictures([...e.currentTarget.files ?? []]); e.currentTarget.value = ''; }} />
      <div className={styles.inks} role="group" aria-label="Colour">{INKS.map(([color, label]) => <button key={color} type="button" aria-label={label} title={label} aria-pressed={pencil.color === color} style={{ '--ink-color': color } as CSSProperties} onClick={() => onPencil({ ...pencil, color })} />)}</div>
      <div className={styles.sizes} role="group" aria-label="Thickness">{(['Thin', 'Medium', 'Thick'] as const).map((label, i) => <button key={label} type="button" aria-label={label} title={label} aria-pressed={pencil.size === i} onClick={() => onPencil({ ...pencil, size: i as 0 })}><i style={{ height: [2, 5, 10][i] }} /></button>)}</div>
      <p>Paste a picture with Ctrl+V, or drag it here from a folder. Shift draws straight lines.</p>
    </div>
  );
}

/** The name can be left empty while it is written: until something else is written, the sheet keeps the one it had. */
function SheetName({ name, onName }: { name: string; onName: (name: string) => void }) {
  const [empty, setEmpty] = useState<string | null>(null), before = useRef(name);
  return <label>Name<input value={empty ?? name} maxLength={LIMITS.name} onFocus={() => { before.current = name; }} onBlur={() => { if (empty !== null) { setEmpty(null); if (name !== before.current) onName(before.current); } }}
    onChange={(e) => { const next = e.target.value; if (next.trim()) { setEmpty(null); onName(next); } else setEmpty(next); }} /></label>;
}
/** The sheets one over another, seen from the side, with a live miniature of each one. */
export function SheetStack({ board, page, front, extent, hosts, planes, onFront, onBoard, onProblem }: {
  board: Board; page: string; front: string; onFront: (id: string) => void; onBoard: (change: (b: Board) => Board, group?: string) => void; onProblem: (text: string) => void;
  /** The part of the drawing that the miniatures show. */ extent: Rect; /** SVG content for the sheets that the page draws. */ hosts: Record<string, ReactNode>;
  /** A sheet that the page draws in several ways is one plane for each of them. Choosing one brings the sheet to the front. */ planes?: Record<string, { id: string; name: string; current: boolean; drawing: ReactNode; extent: Rect; onOpen: () => void }[]>;
}) {
  const list = useRef<HTMLOListElement>(null), [asking, setAsking] = useState<string | null>(null), current = board.sheets.find((s) => s.id === front), at = board.sheets.findIndex((s) => s.id === front);
  const add = useCallback(() => { let made: ReturnType<typeof addSheet>; try { made = addSheet(board); } catch (e) { onProblem((e as Error).message); return; } onBoard(() => made.board); onFront(made.id); }, [board, onBoard, onFront, onProblem]);
  return (
    <div className={styles.stack}>
      <ol ref={list} aria-label="Sheets, from the top one to the lowest">{board.sheets.toReversed().flatMap((s) => (planes?.[s.id] ?? [null]).map((p) => { const inFront = s.id === front && (!p || p.current), box = p?.extent ?? extent; return (
        <li key={p ? `${s.id}/${p.id}` : s.id} className={styles.paper} data-front={inFront} data-shown={s.visible} data-paper={s.paper}>
          <button type="button" className={styles.plane} aria-current={inFront ? 'true' : undefined} onClick={() => { if (!s.visible) onBoard((b) => updateSheet(b, s.id, { visible: true })); p?.onOpen(); onFront(s.id); }}>
            <i><svg viewBox={`${box.x} ${box.y} ${box.width} ${box.height}`} preserveAspectRatio="xMidYMid meet" aria-hidden="true">{p ? p.drawing : s.kind === 'host' ? hosts[s.id] : s.marks.map((m) => (m.page === page ? <MarkView key={m.id} mark={m} /> : null))}</svg></i><strong>{p?.name ?? s.name}</strong></button>
          {(!p || p.current) && <button type="button" className={styles.eye} role="switch" aria-checked={s.visible} aria-label={`Show ${s.name}`} title={s.visible ? 'Hide this sheet' : 'Show this sheet'} onClick={() => onBoard((b) => updateSheet(b, s.id, { visible: !s.visible }))}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12Q12 2 22 12Q12 22 2 12Z" /><circle cx="12" cy="12" r="3" />{!s.visible && <path d="M4 21L20 3" />}</svg></button>}
        </li>); }))}</ol>
      <button type="button" className={styles.add} onClick={add}>New sheet</button>
      {current && <section className={styles.current} aria-label={`Sheet ${current.name}`}>
        {current.kind === 'free' && <><SheetName key={current.id} name={current.name} onName={(name) => onBoard((b) => updateSheet(b, current.id, { name }), `name:${current.id}`)} />
          <div role="group" aria-label="Paper" className={styles.papers}>{(Object.keys(PAPERS) as PaperId[]).map((p) => <button key={p} type="button" className={styles.paper} data-paper={p} aria-label={PAPERS[p]} title={PAPERS[p]} aria-pressed={current.paper === p} onClick={() => onBoard((b) => updateSheet(b, current.id, { paper: p }))} />)}</div></>}
        <div className={styles.order}><button type="button" disabled={at === board.sheets.length - 1} onClick={() => onBoard((b) => raise(b, current.id, 1))}>Move up</button><button type="button" disabled={at === 0} onClick={() => onBoard((b) => raise(b, current.id, -1))}>Move down</button>
          {current.kind === 'free' && (asking === current.id ? <><button type="button" data-danger onClick={() => { setAsking(null); onFront(board.sheets.find((s) => s.kind === 'host')?.id ?? board.sheets[0].id); onBoard((b) => removeSheet(b, current.id)); }}>Delete it</button><button type="button" onClick={() => setAsking(null)}>Keep it</button></> : <button type="button" onClick={() => setAsking(current.id)}>Delete</button>)}</div>
      </section>}
    </div>
  );
}
