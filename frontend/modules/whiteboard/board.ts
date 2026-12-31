/** Drawings on sheets that lie one over another. Whole immutable values, a strict reader and the geometry of the marks. */
export type Point = [number, number];
export type Rect = { x: number; y: number; width: number; height: number };
type Common = { id: string; /** The page of the document that owns the mark; each page shows its own. */ page: string };
export type Stroke = Common & { type: 'pen' | 'marker'; points: Point[]; color: string; width: number };
export type Shape = Common & { type: 'line' | 'arrow' | 'box'; from: Point; to: Point; color: string; width: number };
export type Text = Common & { type: 'text'; at: Point; text: string; size: number; color: string };
export type Picture = Common & { type: 'picture'; at: Point; size: [number, number]; image: string; name: string };
export type Mark = Stroke | Shape | Text | Picture;
/** `host` is a sheet that the page draws itself, for example a diagram: it is shown, hidden and ordered like the others. */
export type Sheet = { id: string; name: string; kind: 'free' | 'host'; paper: PaperId; visible: boolean; marks: Mark[] };
/** Sheets from the lowest to the highest. */
export type Board = { format: 'rage.whiteboard'; version: 1; id: string; sheets: Sheet[] };

export const PAPERS = { white: 'White', tracing: 'Tracing', graph: 'Graph', rose: 'Rose', mint: 'Mint', lilac: 'Lilac' } as const;
export type PaperId = keyof typeof PAPERS;
export const INKS = [['#111111', 'Black'], ['#1f5fd0', 'Blue'], ['#c8261c', 'Red'], ['#0b7a3b', 'Green'], ['#e07b00', 'Orange'], ['#f7d038', 'Yellow']] as const;
export const LIMITS = { sheets: 24, marks: 4000, points: 4000, text: 2000, name: 60 } as const;

export class BoardError extends Error { constructor(public path: string, message: string) { super(`${path}: ${message}`); this.name = 'BoardError'; } }
const isObject = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v);
function exact(v: unknown, path: string, keys: string[]): Record<string, unknown> {
  if (!isObject(v)) throw new BoardError(path, 'Expected an object.');
  const wrong = Object.keys(v).find((k) => !keys.includes(k)) ?? keys.find((k) => !Object.hasOwn(v, k));
  if (wrong !== undefined) throw new BoardError(path, `Unexpected or missing "${wrong}".`);
  return v;
}
const text = (v: unknown, path: string, most: number, empty = false) => { if (typeof v !== 'string' || v.length > most || (!empty && !v.trim())) throw new BoardError(path, 'Expected a text.'); };
const real = (v: unknown, path: string, least = -1e6, most = 1e6) => { if (typeof v !== 'number' || !Number.isFinite(v) || v < least || v > most) throw new BoardError(path, 'Expected a number in range.'); };
const pair = (v: unknown, path: string, least?: number) => { if (!Array.isArray(v) || v.length !== 2) throw new BoardError(path, 'Expected two numbers.'); v.forEach((x) => real(x, path, least)); };
const color = (v: unknown, path: string) => { if (typeof v !== 'string' || !/^#[0-9a-f]{6}$/i.test(v)) throw new BoardError(path, 'Expected a colour.'); };
const KEYS: Record<Mark['type'], string[]> = { pen: ['points', 'color', 'width'], marker: ['points', 'color', 'width'], line: ['from', 'to', 'color', 'width'], arrow: ['from', 'to', 'color', 'width'], box: ['from', 'to', 'color', 'width'], text: ['at', 'text', 'size', 'color'], picture: ['at', 'size', 'image', 'name'] };
function readMark(v: unknown, path: string) {
  const type = isObject(v) ? v.type : null; if (typeof type !== 'string' || !Object.hasOwn(KEYS, type)) throw new BoardError(path, 'Unknown mark.');
  const m = exact(v, path, ['id', 'page', 'type', ...KEYS[type as Mark['type']]]); text(m.id, `${path}.id`, 80); text(m.page, `${path}.page`, 120, true);
  if ('color' in m) color(m.color, `${path}.color`);
  if ('width' in m) real(m.width, `${path}.width`, 0.1, 200);
  if ('points' in m) { if (!Array.isArray(m.points) || !m.points.length || m.points.length > LIMITS.points) throw new BoardError(`${path}.points`, 'Expected points.'); m.points.forEach((p) => pair(p, `${path}.points`)); }
  if ('from' in m) { pair(m.from, `${path}.from`); pair(m.to, `${path}.to`); }
  if ('at' in m) pair(m.at, `${path}.at`);
  if (type === 'text') { text(m.text, `${path}.text`, LIMITS.text); real(m.size, `${path}.size`, 1, 1000); }
  if (type === 'picture') { pair(m.size, `${path}.size`, 1); text(m.image, `${path}.image`, 120); text(m.name, `${path}.name`, 200, true); }
}
export function readBoard(value: unknown): Board {
  const b = exact(value, 'board', ['format', 'version', 'id', 'sheets']);
  if (b.format !== 'rage.whiteboard' || b.version !== 1) throw new BoardError('board', 'These sheets were made by another version.');
  text(b.id, 'board.id', 200);
  if (!Array.isArray(b.sheets) || b.sheets.length > LIMITS.sheets) throw new BoardError('board.sheets', 'Expected a list of sheets.');
  const ids = new Set<unknown>(), once = (id: unknown, path: string) => { if (ids.has(id)) throw new BoardError(path, 'Repeated identity.'); ids.add(id); };
  b.sheets.forEach((v, i) => {
    const path = `sheets[${i}]`, s = exact(v, path, ['id', 'name', 'kind', 'paper', 'visible', 'marks']); text(s.id, `${path}.id`, 80); once(s.id, path); text(s.name, `${path}.name`, LIMITS.name);
    if (s.kind !== 'free' && s.kind !== 'host') throw new BoardError(`${path}.kind`, 'Unknown kind.');
    if (typeof s.paper !== 'string' || !Object.hasOwn(PAPERS, s.paper)) throw new BoardError(`${path}.paper`, 'Unknown paper.');
    if (typeof s.visible !== 'boolean') throw new BoardError(`${path}.visible`, 'Expected true or false.');
    if (!Array.isArray(s.marks) || s.marks.length > LIMITS.marks || (s.kind === 'host' && s.marks.length)) throw new BoardError(`${path}.marks`, 'Unexpected list of marks.');
    s.marks.forEach((m, k) => { readMark(m, `${path}.marks[${k}]`); once((m as Mark).id, `${path}.marks[${k}]`); });
  });
  return value as Board;
}

// Edits
export const newId = () => crypto.randomUUID();
export const sheetOf = (board: Board, id: string) => board.sheets.find((s) => s.id === id);
const withSheet = (board: Board, id: string, f: (s: Sheet) => Sheet): Board => ({ ...board, sheets: board.sheets.map((s) => (s.id === id ? f(s) : s)) });
export const updateSheet = (board: Board, id: string, change: Partial<Pick<Sheet, 'name' | 'paper' | 'visible'>>) => withSheet(board, id, (s) => ({ ...s, ...change }));
export const putMark = (board: Board, sheet: string, mark: Mark) => withSheet(board, sheet, (s) => {
  if (s.kind !== 'free') return s;
  const known = s.marks.some((m) => m.id === mark.id);
  if (!known && s.marks.length >= LIMITS.marks) throw new BoardError('board', `A sheet holds up to ${LIMITS.marks} marks. Continue on a new sheet.`);
  return { ...s, marks: known ? s.marks.map((m) => (m.id === mark.id ? mark : m)) : [...s.marks, mark] };
});
export const dropMarks = (board: Board, sheet: string, ids: readonly string[]) => (ids.length ? withSheet(board, sheet, (s) => ({ ...s, marks: s.marks.filter((m) => !ids.includes(m.id)) })) : board);
/** Over the sheet `above`, or on top of all. It takes the first paper and a name that no sheet has. */
export function addSheet(board: Board, above: string | null = null, name?: string): { board: Board; id: string } {
  if (board.sheets.length >= LIMITS.sheets) throw new BoardError('board', `There can be up to ${LIMITS.sheets} sheets.`);
  const papers = (Object.keys(PAPERS) as PaperId[]).filter((p) => p !== 'white'), used = board.sheets.map((s) => s.paper), id = newId();
  const paper = papers.find((p) => !used.includes(p)) ?? papers[board.sheets.length % papers.length];
  let n = board.sheets.filter((s) => s.kind === 'free').length + 1; while (board.sheets.some((s) => s.name === `Sheet ${n}`)) n++;
  const at = above === null ? board.sheets.length : board.sheets.findIndex((s) => s.id === above) + 1, sheets = [...board.sheets];
  sheets.splice(at, 0, { id, name: name ?? `Sheet ${n}`, kind: 'free', paper, visible: true, marks: [] }); return { board: { ...board, sheets }, id };
}
/** Over the others. Refused as a whole when they do not fit. */
export function appendSheets(board: Board, sheets: Sheet[]): Board {
  if (board.sheets.length + sheets.length > LIMITS.sheets) throw new BoardError('board', `There can be up to ${LIMITS.sheets} sheets, and these would make ${board.sheets.length + sheets.length}. Nothing was added.`);
  return { ...board, sheets: [...board.sheets, ...sheets] };
}
export const removeSheet = (board: Board, id: string): Board => ({ ...board, sheets: board.sheets.filter((s) => s.id !== id || s.kind === 'host') });
/** Up is towards the person. */
export function raise(board: Board, id: string, by: 1 | -1): Board {
  const i = board.sheets.findIndex((s) => s.id === id), j = i + by; if (i < 0 || j < 0 || j >= board.sheets.length) return board;
  const sheets = [...board.sheets]; [sheets[i], sheets[j]] = [sheets[j], sheets[i]]; return { ...board, sheets };
}
export const imagesOf = (board: Board) => new Set(board.sheets.flatMap((s) => s.marks.flatMap((m) => (m.type === 'picture' ? [m.image] : []))));

// Geometry
const between = (a: Point, b: Point): Rect => ({ x: Math.min(a[0], b[0]), y: Math.min(a[1], b[1]), width: Math.abs(a[0] - b[0]), height: Math.abs(a[1] - b[1]) });
export const LINE = 1.25;
export function boundsOf(m: Mark): Rect {
  if (m.type === 'picture') return { x: m.at[0], y: m.at[1], width: m.size[0], height: m.size[1] };
  if (m.type === 'text') { const rows = m.text.split('\n'); return { x: m.at[0], y: m.at[1], width: Math.max(...rows.map((r) => r.length), 1) * m.size * 0.56, height: rows.length * m.size * LINE }; }
  if ('from' in m) return between(m.from, m.to);
  const xs = m.points.map((p) => p[0]), ys = m.points.map((p) => p[1]); let left = Infinity, right = -Infinity, top = Infinity, low = -Infinity;
  for (const x of xs) { left = Math.min(left, x); right = Math.max(right, x); } for (const y of ys) { top = Math.min(top, y); low = Math.max(low, y); }
  return { x: left, y: top, width: right - left, height: low - top };
}
export function union(rects: Rect[]): Rect | null {
  if (!rects.length) return null;
  const x = Math.min(...rects.map((r) => r.x)), y = Math.min(...rects.map((r) => r.y));
  return { x, y, width: Math.max(...rects.map((r) => r.x + r.width)) - x, height: Math.max(...rects.map((r) => r.y + r.height)) - y };
}
/** Distance from a point to a segment. */
export function distance([x, y]: Point, [ax, ay]: Point, [bx, by]: Point): number {
  const dx = bx - ax, dy = by - ay, size = dx * dx + dy * dy, t = size ? Math.max(0, Math.min(1, ((x - ax) * dx + (y - ay) * dy) / size)) : 0;
  return Math.hypot(x - ax - t * dx, y - ay - t * dy);
}
export function touches(m: Mark, p: Point, reach: number): boolean {
  const r = boundsOf(m), wide = reach + ('width' in m ? m.width / 2 : 0);
  if (p[0] < r.x - wide || p[1] < r.y - wide || p[0] > r.x + r.width + wide || p[1] > r.y + r.height + wide) return false;
  if (m.type === 'text' || m.type === 'picture') return true;
  if (m.type === 'line' || m.type === 'arrow') return distance(p, m.from, m.to) <= wide;
  if (m.type === 'box') { const c: Point[] = [[r.x, r.y], [r.x + r.width, r.y], [r.x + r.width, r.y + r.height], [r.x, r.y + r.height]]; return c.some((q, i) => distance(p, q, c[(i + 1) % 4]) <= wide); }
  if (!('points' in m)) return false;
  return m.points.length === 1 ? Math.hypot(p[0] - m.points[0][0], p[1] - m.points[0][1]) <= wide : m.points.some((q, i) => i > 0 && distance(p, m.points[i - 1], q) <= wide);
}
/** The highest mark of a page under a point. */
export const markAt = (sheet: Sheet, page: string, p: Point, reach: number) => sheet.marks.findLast((m) => m.page === page && touches(m, p, reach)) ?? null;
const shift = ([x, y]: Point, dx: number, dy: number): Point => [x + dx, y + dy];
export function moved(m: Mark, dx: number, dy: number): Mark {
  if ('at' in m) return { ...m, at: shift(m.at, dx, dy) };
  if ('from' in m) return { ...m, from: shift(m.from, dx, dy), to: shift(m.to, dx, dy) };
  return { ...m, points: m.points.map((p) => shift(p, dx, dy)) };
}
/** Pulls the lower right corner of a mark to a point. Pictures and texts keep their proportions. */
export function resized(m: Mark, to: Point): Mark {
  const r = boundsOf(m), scale = Math.max(0.02, Math.max((to[0] - r.x) / (r.width || 1), (to[1] - r.y) / (r.height || 1)));
  if (m.type === 'picture') return { ...m, size: [Math.max(12, m.size[0] * scale), Math.max(12, m.size[1] * scale)] };
  if (m.type === 'text') return { ...m, size: Math.min(400, Math.max(6, m.size * scale)) };
  if ('from' in m) { const x = (v: number) => (v === r.x ? v : to[0]), y = (v: number) => (v === r.y ? v : to[1]); return { ...m, from: [x(m.from[0]), y(m.from[1])], to: [x(m.to[0]), y(m.to[1])] }; }
  const sx = r.width ? Math.max(0.02, (to[0] - r.x) / r.width) : 1, sy = r.height ? Math.max(0.02, (to[1] - r.y) / r.height) : 1;
  return { ...m, points: m.points.map(([x, y]) => [r.x + (x - r.x) * sx, r.y + (y - r.y) * sy]) };
}
/** Leaves out the points that do not change a stroke by more than `reach` (Ramer, Douglas and Peucker). */
export function simplified(points: Point[], reach: number): Point[] {
  if (points.length < 3) return points;
  const keep = new Uint8Array(points.length), stack: [number, number][] = [[0, points.length - 1]]; keep[0] = keep[points.length - 1] = 1;
  while (stack.length) {
    const [a, b] = stack.pop()!; let far = 0, at = -1;
    for (let i = a + 1; i < b; i++) { const d = distance(points[i], points[a], points[b]); if (d > far) { far = d; at = i; } }
    if (at > 0 && far > reach) { keep[at] = 1; stack.push([a, at], [at, b]); }
  }
  return points.filter((_, i) => keep[i]);
}
/** A smooth path through the points of a stroke. */
export function pathOf(points: Point[]): string {
  const f = (v: number) => Math.round(v * 10) / 10, [first, ...rest] = points;
  if (!rest.length) return `M${f(first[0])} ${f(first[1])}h.01`;
  let d = `M${f(first[0])} ${f(first[1])}`;
  for (let i = 1; i < points.length - 1; i++) d += `Q${f(points[i][0])} ${f(points[i][1])} ${f((points[i][0] + points[i + 1][0]) / 2)} ${f((points[i][1] + points[i + 1][1]) / 2)}`;
  const last = points[points.length - 1]; return `${d}L${f(last[0])} ${f(last[1])}`;
}
/** Horizontal, vertical or at 45 degrees. */
export function straight(from: Point, to: Point): Point {
  const dx = to[0] - from[0], dy = to[1] - from[1], step = Math.PI / 4, angle = Math.round(Math.atan2(dy, dx) / step) * step, size = Math.hypot(dx, dy);
  return [from[0] + Math.round(size * Math.cos(angle) * 10) / 10, from[1] + Math.round(size * Math.sin(angle) * 10) / 10];
}
