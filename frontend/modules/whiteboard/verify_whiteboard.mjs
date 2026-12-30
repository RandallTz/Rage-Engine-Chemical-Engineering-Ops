// The document, the edits and the geometry of the sheets. Drawing and storage are checked in the browser by the page that uses them.
import assert from 'node:assert/strict';
import { load } from '../load-module.mjs';
const B = load('modules/whiteboard/board'), copy = (v) => structuredClone(v), refused = (b, change, text) => { const c = copy(b); change(c); assert.throws(() => B.readBoard(c), B.BoardError, text); };
const near = (a, b) => assert.ok(Math.abs(a - b) < 1e-9, `${a} is not ${b}`);
let board = { format: 'rage.whiteboard', version: 1, id: 'p', sheets: [{ id: 'host', name: 'Plant', kind: 'host', paper: 'white', visible: true, marks: [] }] };
const first = B.addSheet(board), second = B.addSheet(first.board, 'host'); board = second.board;
assert.deepEqual(board.sheets.map((s) => s.id), ['host', second.id, first.id], 'a sheet goes over the one named'); assert.equal(new Set(board.sheets.map((s) => s.paper)).size, 3, 'each sheet has another paper'); assert.equal(new Set(board.sheets.map((s) => s.name)).size, 3);
const pen = { id: 'a', page: '', type: 'pen', points: [[0, -30], [100, -30]], color: '#111111', width: 4 }, box = { id: 'b', page: '', type: 'box', from: [100, 100], to: [0, 0], color: '#111111', width: 2 }, text = { id: 'c', page: 'x', type: 'text', at: [10, 10], text: 'One\nTwo', size: 20, color: '#111111' }, picture = { id: 'd', page: '', type: 'picture', at: [200, 0], size: [150, 100], image: 'i', name: 'potatoes' };
for (const m of [pen, box, text, picture]) board = B.putMark(board, first.id, m); assert.equal(B.readBoard(copy(board)).sheets[2].marks.length, 4); assert.deepEqual([...B.imagesOf(board)], ['i']);
assert.equal(B.putMark(board, first.id, { ...pen, width: 9 }).sheets[2].marks.length, 4, 'a known mark is replaced'); assert.equal(B.putMark(board, 'host', pen).sheets[0].marks.length, 0, 'the page draws its own sheet');
assert.equal(B.dropMarks(board, first.id, ['a', 'd']).sheets[2].marks.length, 2); assert.equal(B.dropMarks(board, first.id, []), board); assert.equal(B.removeSheet(board, 'host').sheets.length, 3, 'a sheet of the page is not deleted'); assert.equal(B.removeSheet(board, first.id).sheets.length, 2);
assert.deepEqual(B.raise(board, 'host', 1).sheets.map((s) => s.id), [second.id, 'host', first.id]); assert.equal(B.raise(board, 'host', -1), board); assert.equal(B.raise(board, first.id, 1), board);
let many = board; while (many.sheets.length < B.LIMITS.sheets) many = B.addSheet(many).board; assert.throws(() => B.addSheet(many), B.BoardError);
const full = { ...board, sheets: [{ ...board.sheets[2], marks: Array.from({ length: B.LIMITS.marks }, (_, i) => ({ ...pen, id: `m${i}` })) }] }; assert.throws(() => B.putMark(full, first.id, pen), B.BoardError);

const S = 2; // The sheet with marks.
refused(board, (b) => { b.version = 2; }); refused(board, (b) => { b.extra = 1; }); refused(board, (b) => { b.sheets[S].paper = 'toString'; }); refused(board, (b) => { b.sheets[S].marks[0].type = 'constructor'; }); refused(board, (b) => { b.sheets[S].marks[0].points[0][0] = NaN; }); refused(board, (b) => { b.sheets[S].marks[0].points = []; });
refused(board, (b) => { b.sheets[S].marks[1].id = 'a'; }, 'repeated mark'); refused(board, (b) => { b.sheets[S].marks[0].color = 'url(x)'; }); refused(board, (b) => { b.sheets[0].marks.push(pen); }, 'marks on a sheet of the page'); refused(board, (b) => { b.sheets[S].marks[3].size = [0, 10]; }); refused(board, (b) => { b.sheets[S].marks[3].href = 'http://x'; }); refused(board, (b) => { delete b.sheets[S].visible; });

const sheet = board.sheets[S];
assert.equal(B.markAt(sheet, '', [50, -27], 2).id, 'a', 'within the width of the line'); assert.equal(B.markAt(sheet, '', [50, 50], 5), null, 'a box is touched at its edge'); assert.equal(B.markAt(sheet, '', [99, 50], 5).id, 'b'); assert.equal(B.markAt(sheet, '', [250, 50], 1).id, 'd'); assert.equal(B.markAt(sheet, '', [15, 60], 1), null, 'the marks of another page are not touched'); assert.equal(B.markAt(sheet, 'x', [15, 45], 1).id, 'c');
near(B.distance([0, 5], [0, 0], [10, 0]), 5); near(B.distance([13, 4], [0, 0], [10, 0]), 5); near(B.distance([3, 4], [0, 0], [0, 0]), 5);
for (const m of [pen, box, text, picture]) { const a = B.boundsOf(m), b = B.boundsOf(B.moved(m, 7, -3)); near(b.x - a.x, 7); near(b.y - a.y, -3); near(a.width, b.width); }
assert.deepEqual(B.resized(picture, [500, 200]).size, [300, 200]); near(B.resized(text, [10 + B.boundsOf(text).width * 2, 0]).size, 40); assert.deepEqual(B.boundsOf(B.resized(box, [50, 80])), { x: 0, y: 0, width: 50, height: 80 }); assert.deepEqual(B.boundsOf(B.resized({ ...pen, points: [[0, 0], [10, 20]] }, [20, 60])), { x: 0, y: 0, width: 20, height: 60 }); assert.ok(B.resized(picture, [-900, -900]).size.every((v) => v >= 12), 'never turned over');
assert.deepEqual(B.union([B.boundsOf(box), B.boundsOf(picture)]), { x: 0, y: 0, width: 350, height: 100 }); assert.equal(B.union([]), null);
// Fewer points, and none further from the first stroke than the limit.
const wave = Array.from({ length: 900 }, (_, i) => [i, 40 * Math.sin(i / 40)]), few = B.simplified(wave, 0.5); assert.ok(few.length < 120 && few.length > 10); assert.deepEqual([few[0], few.at(-1)], [wave[0], wave.at(-1)]); for (const p of wave) assert.ok(Math.min(...few.slice(1).map((q, i) => B.distance(p, few[i], q))) <= 0.5 + 1e-9);
assert.equal(B.simplified([[0, 0], [5, 0], [10, 0]], 0.1).length, 2); assert.match(B.pathOf([[1, 2]]), /^M1 2h/); assert.match(B.pathOf(few), /^M0 0Q/);
assert.deepEqual(B.straight([0, 0], [100, 9]), [100.4, 0]); const slant = B.straight([0, 0], [50, 45]); near(slant[0], slant[1]);
console.log('whiteboard: document, sheets, marks and geometry');
