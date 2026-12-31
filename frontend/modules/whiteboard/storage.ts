/** Boards and their pictures in IndexedDB, which holds far more than localStorage. A picture is written once; a board on each change. */
import { appendSheets, imagesOf, newId, readBoard, type Board } from './board';

const NAME = 'rage-whiteboard', BOARDS = 'boards', IMAGES = 'images', DAY = 86_400_000;
export type SavedBoard = { board: Board; stamp: string };
export type BoardProblem = 'conflict' | 'full' | 'invalid' | 'unavailable';
export class BoardStorageError extends Error { constructor(public code: BoardProblem, message: string, options?: ErrorOptions) { super(message, options); this.name = 'BoardStorageError'; } }
const ask = <T,>(r: IDBRequest<T>) => new Promise<T>((yes, no) => { r.onsuccess = () => yes(r.result); r.onerror = () => no(r.error); });
let opening: Promise<IDBDatabase> | null = null;
function open(): Promise<IDBDatabase> {
  opening ??= new Promise<IDBDatabase>((yes, no) => {
    const r = indexedDB.open(NAME, 1);
    r.onupgradeneeded = () => { r.result.createObjectStore(BOARDS); r.result.createObjectStore(IMAGES).createIndex('board', 'board'); };
    r.onsuccess = () => { r.result.onversionchange = () => { r.result.close(); opening = null; }; r.result.onclose = () => { opening = null; }; yes(r.result); };
    r.onerror = () => no(r.error);
  }).catch((cause) => { opening = null; throw new BoardStorageError('unavailable', 'This browser does not allow the page to keep drawings.', { cause }); });
  return opening;
}
async function change<T>(stores: string[], work: (t: IDBTransaction) => Promise<T>): Promise<T> {
  const t = (await open()).transaction(stores, 'readwrite'), done = new Promise<void>((yes, no) => { t.oncomplete = () => yes(); t.onabort = () => no(t.error); });
  done.catch(() => {});
  try { const result = await work(t); await done; return result; }
  catch (e) {
    try { t.abort(); } catch { /* It had ended. */ }
    if (e instanceof BoardStorageError) throw e;
    const full = (e as Error)?.name === 'QuotaExceededError' || t.error?.name === 'QuotaExceededError';
    throw new BoardStorageError(full ? 'full' : 'unavailable', full ? 'The browser has no more room: the last changes of the sheets are not saved. Export the sheets, then delete some pictures.' : 'The browser could not save the sheets.', { cause: e });
  }
}
const parse = (saved: { stamp: string; board: unknown }): SavedBoard => { try { return { stamp: saved.stamp, board: readBoard(saved.board) }; } catch (cause) { throw new BoardStorageError('invalid', `The saved sheets cannot be read. ${(cause as Error).message}`, { cause }); } };
export async function loadBoard(id: string): Promise<SavedBoard | null> {
  const saved = await ask((await open()).transaction(BOARDS).objectStore(BOARDS).get(id)); return saved ? parse(saved) : null;
}
/** `stamp` is the one of the last load or save, null when there was none. A copy written elsewhere is never replaced without `force`. */
export function saveBoard(board: Board, stamp: string | null, force = false): Promise<SavedBoard> {
  readBoard(board);
  return change([BOARDS], async (t) => {
    const store = t.objectStore(BOARDS), other = await ask(store.get(board.id));
    if (!force && (other?.stamp ?? null) !== stamp) throw new BoardStorageError('conflict', 'The sheets were changed in another window.');
    const saved = { board, stamp: newId() }; store.put(saved, board.id); return saved;
  });
}
export const deleteBoard = (id: string) => change([BOARDS, IMAGES], async (t) => { t.objectStore(BOARDS).delete(id); const images = t.objectStore(IMAGES); for (const key of await ask(images.index('board').getAllKeys(id))) images.delete(key); });

/** Pictures that no sheet uses are kept for a day, because Undo can bring them back. */
export async function forgetUnusedImages(board: Board) {
  const used = imagesOf(board);
  await change([IMAGES], async (t) => { const s = t.objectStore(IMAGES), index = s.index('board'), [rows, keys] = await Promise.all([ask(index.getAll(board.id)), ask(index.getAllKeys(board.id))]); rows.forEach((r, i) => { if (!used.has(String(keys[i])) && Date.now() - r.at > DAY) s.delete(keys[i]); }); });
}
export async function saveImage(board: string, blob: Blob, id = newId()): Promise<string> { await change([IMAGES], async (t) => { t.objectStore(IMAGES).put({ board, blob, at: Date.now() }, id); }); return id; }
export const loadImage = async (id: string): Promise<Blob | null> => (await ask((await open()).transaction(IMAGES).objectStore(IMAGES).get(id)))?.blob ?? null;

/** Any picture that the browser can show, redrawn at a size that is enough for a board. Nothing inside the file is kept but its pixels. */
export async function shrink(file: Blob, most = 1800): Promise<{ blob: Blob; width: number; height: number }> {
  const url = URL.createObjectURL(file);
  try {
    const img = new Image(); img.src = url;
    try { await img.decode(); } catch (cause) { throw new Error('This file is not a picture that the browser can show.', { cause }); }
    const w = img.naturalWidth || 600, h = img.naturalHeight || 600, k = Math.min(1, most / Math.max(w, h)), canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(w * k)); canvas.height = Math.max(1, Math.round(h * k)); canvas.getContext('2d')!.drawImage(img, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise<Blob | null>((yes) => canvas.toBlob(yes, 'image/webp', 0.9)); if (!blob) throw new Error('The browser could not read this picture.');
    return { blob, width: canvas.width, height: canvas.height };
  } finally { URL.revokeObjectURL(url); }
}

// A file with the sheets and their pictures, to keep a copy or to take them to another computer.
const toText = (blob: Blob) => new Promise<string>((yes, no) => { const r = new FileReader(); r.onload = () => yes(String(r.result)); r.onerror = () => no(r.error); r.readAsDataURL(blob); });
export async function exportBoard(board: Board): Promise<string> {
  const images: Record<string, string> = {}; for (const id of imagesOf(board)) { const blob = await loadImage(id); if (blob) images[id] = await toText(blob); }
  return `${JSON.stringify({ format: 'rage.whiteboard-file', version: 1, board, images })}\n`;
}
/** What is stored for a board, as it is and with its pictures, also when `readBoard` refuses it. Null when nothing is stored. */
export async function exportStored(id: string): Promise<string | null> {
  const t = (await open()).transaction([BOARDS, IMAGES]), index = t.objectStore(IMAGES).index('board');
  const [saved, keys, rows] = await Promise.all([ask(t.objectStore(BOARDS).get(id)), ask(index.getAllKeys(id)), ask(index.getAll(id))]); if (!saved) return null;
  const images = Object.fromEntries(await Promise.all(rows.map(async (r, i) => [String(keys[i]), await toText(r.blob)])));
  return `${JSON.stringify({ format: 'rage.whiteboard-file', version: 1, board: saved.board, images })}\n`;
}
/** The free sheets of a file, with new identities, over those of `into`: nothing is replaced. */
export async function importSheets(source: string, into: Board): Promise<Board> {
  let value: { format?: unknown; version?: unknown; board?: unknown; images?: unknown };
  try { value = JSON.parse(source); } catch (cause) { throw new Error('The file is not a file of sheets.', { cause }); }
  if (value?.format !== 'rage.whiteboard-file' || value.version !== 1) throw new Error('The file is not a file of sheets.');
  const board = readBoard(value.board), images = (value.images ?? {}) as Record<string, unknown>, renamed = new Map<string, string>(), free = board.sheets.filter((s) => s.kind === 'free');
  appendSheets(into, free); // Before any picture is kept.
  for (const id of imagesOf(board)) {
    const data = images[id]; if (typeof data !== 'string' || !/^data:image\/(webp|png|jpeg);base64,/.test(data)) continue;
    const bytes = Uint8Array.from(atob(data.slice(data.indexOf(',') + 1)), (c) => c.charCodeAt(0));
    renamed.set(id, await saveImage(into.id, (await shrink(new Blob([bytes], { type: data.slice(5, data.indexOf(';')) }))).blob));
  }
  const sheets = free.map((s) => ({ ...s, id: newId(), marks: s.marks.map((m) => ({ ...m, id: newId(), ...(m.type === 'picture' ? { image: renamed.get(m.image) ?? m.image } : {}) })) }));
  return readBoard(appendSheets(into, sheets));
}
