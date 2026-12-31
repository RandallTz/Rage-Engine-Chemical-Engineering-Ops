/** Lines that go back, from the right side of a node to the left side of an earlier one. The ordinary line crosses in the middle
 *  of both heights; where a node is in its way it would lie over that node and over the line that goes forward. Such a line goes
 *  below the nodes instead, each one in a lane of its own. */
type Side = 'left' | 'right' | 'top' | 'bottom';
type Box = { id: string; position: [number, number]; width: number; height: number; ports: { id: string; side: Side; x: number; y: number }[] };
type End = { node: string; port: string };
/** Height of the lane, and how far from its two ends the line goes down and up. */
export type Return = { low: number; reach: number };
/** Distance to the lowest node, with room for a name under it; and between two lanes, with room for the notes of a line. */
export const FIRST_LANE = 52, LANE = 56, REACH = 22, NOTES = 48;

export function returns(nodes: Box[], edges: { id: string; from: End; to: End }[]): Map<string, Return> {
  const boxes = new Map(nodes.map((n) => [n.id, n]));
  const place = (end: End) => { const n = boxes.get(end.node), p = n?.ports.find((x) => x.id === end.port); return n && p && { side: p.side, x: n.position[0] + p.x, y: n.position[1] + p.y }; };
  const found = edges.flatMap((e) => {
    const a = place(e.from), b = place(e.to);
    if (!a || !b || a.side !== 'right' || b.side !== 'left' || b.x >= a.x) return [];
    const left = b.x - REACH, right = a.x + REACH, middle = (a.y + b.y) / 2, crossed = nodes.filter((n) => n.position[0] < right && n.position[0] + n.width > left);
    return crossed.some((n) => n.position[1] - 4 < middle && middle < n.position[1] + n.height + 4) ? [{ id: e.id, left, right, floor: Math.max(...crossed.map((n) => n.position[1] + n.height)) }] : [];
  }).sort((p, q) => p.right - p.left - (q.right - q.left) || (p.id < q.id ? -1 : 1));
  const taken: { left: number; right: number; low: number }[] = [], out = new Map<string, Return>();
  for (const row of found) { // The shorter one is the inner one, so that a line inside another does not cross it.
    const beside = taken.filter((t) => t.left <= row.right && t.right >= row.left), low = Math.max(row.floor + FIRST_LANE, ...beside.map((t) => t.low + LANE));
    taken.push({ left: row.left, right: row.right, low }); out.set(row.id, { low, reach: REACH + 8 * beside.length });
  }
  return out;
}
/** How far the lanes and their notes go below the lowest node. */
export const below = (nodes: Box[], lanes: Map<string, Return>) => (lanes.size ? Math.max(...[...lanes.values()].map((r) => r.low)) + NOTES - Math.max(...nodes.map((n) => n.position[1] + n.height)) : 0);
/** The line, with rounded corners, and the point for its label. */
export function returnPath(sx: number, sy: number, tx: number, ty: number, { low, reach }: Return, r = 3): [string, number, number] {
  const right = sx + reach, left = tx - reach, up = ty < low ? -r : r, down = sy < low ? r : -r;
  return [`M${sx},${sy} H${right - r} Q${right},${sy} ${right},${sy + down} V${low - down} Q${right},${low} ${right - r},${low} H${left + r} Q${left},${low} ${left},${low + up} V${ty - up} Q${left},${ty} ${left + r},${ty} H${tx}`, (left + right) / 2, low];
}
