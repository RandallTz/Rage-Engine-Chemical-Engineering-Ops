/** Lines that go back, from the right side of a node to the left side of an earlier one. The ordinary line crosses in the middle
 *  of both heights; where a node is in its way it would lie over that node and over the line that goes forward. Such a line goes
 *  below the nodes instead, each one in a lane of its own. */
type Side = 'left' | 'right' | 'top' | 'bottom';
type Box = { id: string; position: [number, number]; width: number; height: number; ports: { id: string; side: Side; x: number; y: number }[] };
type End = { node: string; port: string };
/** Height of the lane, and where the line goes down beside its source (`right`) and up beside its target (`left`). */
export type Return = { low: number; left: number; right: number };
/** Distance to the lowest node, with room for a name under it; and between two lanes, with room for the notes of a line. */
export const FIRST_LANE = 52, LANE = 56, REACH = 22, NOTES = 48;
/** Kept between a line and a node; the shortest way out of a source; the shortest way into a target, with room for the arrow. */
const GAP = 6, OUT = 8, IN = 16;

const within = (n: Box, x: number) => x > n.position[0] - GAP && x < n.position[0] + n.width + GAP;
const bottom = (n: Box) => n.position[1] + n.height;
/** Where a line can go up or down beside `end`, towards `way`: at `reach` from it, or at the nearest place clear of every node and of the other lines. */
function beside(end: { node: string; x: number; y: number }, way: 1 | -1, reach: number, nodes: Box[], rails: number[]): number {
  const wanted = end.x + way * reach, least = way > 0 ? OUT : IN, others = nodes.filter((n) => n.id !== end.node);
  const clear = (x: number) => way * (x - end.x) >= least && rails.every((r) => Math.abs(r - x) >= GAP)
    && !nodes.some((n) => within(n, x) && bottom(n) > end.y - GAP) // The lane is below every node that it passes, so all those below the end count.
    && !others.some((n) => n.position[1] - GAP < end.y && end.y < bottom(n) + GAP && n.position[0] < Math.max(x, end.x) && n.position[0] + n.width > Math.min(x, end.x));
  const places = [wanted, ...nodes.flatMap((n) => [n.position[0] - GAP - 2, n.position[0] + n.width + GAP + 2]), ...rails.flatMap((r) => [r - 8, r + 8])];
  return places.filter(clear).sort((p, q) => Math.abs(p - wanted) - Math.abs(q - wanted))[0] ?? wanted;
}
export function returns(nodes: Box[], edges: { id: string; from: End; to: End }[]): Map<string, Return> {
  const boxes = new Map(nodes.map((n) => [n.id, n]));
  const place = (end: End) => { const n = boxes.get(end.node), p = n?.ports.find((x) => x.id === end.port); return n && p && { node: n.id, side: p.side, x: n.position[0] + p.x, y: n.position[1] + p.y }; };
  const passed = (left: number, right: number) => nodes.filter((n) => n.position[0] < right && n.position[0] + n.width > left);
  const found = edges.flatMap((e) => {
    const a = place(e.from), b = place(e.to);
    if (!a || !b || a.side !== 'right' || b.side !== 'left' || b.x >= a.x) return [];
    const left = b.x - REACH, right = a.x + REACH, middle = (a.y + b.y) / 2;
    const over = passed(left, right).some((n) => n.position[1] - 4 < middle && middle < bottom(n) + 4);
    const clips = [a, b].some((end) => nodes.some((n) => within(n, end === a ? right : left) && n.position[1] < Math.max(end.y, middle) && bottom(n) > Math.min(end.y, middle)));
    return over || clips ? [{ id: e.id, a, b, left, right }] : [];
  }).sort((p, q) => p.right - p.left - (q.right - q.left) || (p.id < q.id ? -1 : 1));
  const taken: Return[] = [], out = new Map<string, Return>();
  for (const row of found) { // The shorter one is the inner one, so that a line inside another does not cross it.
    const reach = REACH + 8 * taken.filter((t) => t.left <= row.right && t.right >= row.left).length, rails = taken.flatMap((t) => [t.left, t.right]);
    const right = beside(row.a, 1, reach, nodes, rails), left = beside(row.b, -1, reach, nodes, rails);
    const low = Math.max(Math.max(...passed(left, right).map(bottom)) + FIRST_LANE, ...taken.filter((t) => t.left <= right && t.right >= left).map((t) => t.low + LANE));
    taken.push({ low, left, right }); out.set(row.id, { low, left, right });
  }
  return out;
}
/** Everything drawn, as one box: the nodes and the lanes with their notes. */
export function extent(nodes: Box[], lanes: Map<string, Return>): { x: number; y: number; width: number; height: number } {
  const rows = [...lanes.values()], x = Math.min(...nodes.map((n) => n.position[0]), ...rows.map((r) => r.left)), y = Math.min(...nodes.map((n) => n.position[1]));
  return { x, y, width: Math.max(...nodes.map((n) => n.position[0] + n.width), ...rows.map((r) => r.right)) - x, height: Math.max(...nodes.map(bottom), ...rows.map((r) => r.low + NOTES)) - y };
}
/** The line, with rounded corners, and the point for its label. */
export function returnPath(sx: number, sy: number, tx: number, ty: number, { low, left, right }: Return, r = 3): [string, number, number] {
  const up = ty < low ? -r : r, down = sy < low ? r : -r;
  return [`M${sx},${sy} H${right - r} Q${right},${sy} ${right},${sy + down} V${low - down} Q${right},${low} ${right - r},${low} H${left + r} Q${left},${low} ${left},${low + up} V${ty - up} Q${left},${ty} ${left + r},${ty} H${tx}`, (left + right) / 2, low];
}
