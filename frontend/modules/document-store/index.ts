/** Versioned documents in browser storage (or any Storage), one entry per document, with a size check. */
export type StoredDocument<T> = { document: T; savedAt: string; stamp: string };
export type StoredEntry = { id: string; name: string; savedAt: string; size: number; error: string | null };
export type StoreErrorCode = 'full' | 'too_large' | 'conflict' | 'invalid' | 'missing' | 'unavailable';
export class DocumentStoreError extends Error {
  constructor(public code: StoreErrorCode, message: string, options?: ErrorOptions) { super(message, options); this.name = 'DocumentStoreError'; }
}
export type DocumentStoreOptions<T> = {
  /** Read lazily: storage does not exist while rendering on a server and can be blocked by the browser. */
  storage: () => Storage;
  /** Key prefix. Every key that starts with it belongs to this store. */
  prefix: string;
  /** Word for one document in messages, for example "plant". */
  noun: string;
  /** Strict reader: returns the document or throws. Applied when loading, saving and importing. */
  read: (value: unknown) => T;
  id: (document: T) => string;
  name: (document: T) => string;
  /** Characters admitted for one saved document. */
  limit?: number;
};
const isQuota = (e: unknown) => e instanceof Error && (e.name === 'QuotaExceededError' || e.name === 'NS_ERROR_DOM_QUOTA_REACHED');
const reason = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function createDocumentStore<T>({ storage, prefix, noun, read, id, name, limit = 1_000_000 }: DocumentStoreOptions<T>) {
  const Noun = noun[0].toUpperCase() + noun.slice(1), listeners = new Set<() => void>();
  let cached: { key: string; entries: StoredEntry[] } = { key: '', entries: [] };
  const open = (): Storage => { try { return storage(); } catch (cause) { throw new DocumentStoreError('unavailable', 'This browser does not allow the page to save data.', { cause }); } };
  const changed = () => listeners.forEach((f) => f());
  function parse(raw: string): StoredDocument<T> {
    let value: { savedAt?: unknown; document?: unknown };
    try { value = JSON.parse(raw); } catch (cause) { throw new DocumentStoreError('invalid', `The saved ${noun} is damaged.`, { cause }); }
    try { return { document: read(value?.document), savedAt: String(value.savedAt), stamp: raw }; }
    catch (cause) { throw new DocumentStoreError('invalid', `The saved ${noun} cannot be read. ${reason(cause)}`, { cause }); }
  }
  function list(): StoredEntry[] {
    const s = open(), keys: string[] = [];
    for (let i = 0; i < s.length; i++) { const key = s.key(i); if (key?.startsWith(prefix)) keys.push(key); }
    const rows = keys.sort().map((key) => [key, s.getItem(key) ?? ''] as const), signature = JSON.stringify(rows);
    if (signature === cached.key) return cached.entries;
    const entries = rows.map(([key, raw]): StoredEntry => {
      const entry = { id: key.slice(prefix.length), size: raw.length };
      try { const { document, savedAt } = parse(raw); return { ...entry, name: name(document), savedAt, error: null }; }
      catch (e) { return { ...entry, name: entry.id, savedAt: '', error: reason(e) }; }
    }).sort((a, b) => (a.savedAt < b.savedAt ? 1 : a.savedAt > b.savedAt ? -1 : a.name.localeCompare(b.name)));
    cached = { key: signature, entries };
    return entries;
  }
  return {
    list,
    load(key: string): StoredDocument<T> {
      const raw = open().getItem(prefix + key);
      if (raw === null) throw new DocumentStoreError('missing', `This ${noun} is not saved in this browser.`);
      return parse(raw);
    },
    /** `stamp` is the one returned by the last load or save; null for a new document. Another saved copy gives `conflict`,
     *  a deleted one `missing` and one that cannot be read `invalid`; `force` writes in the three cases. */
    save(document: T, stamp: string | null, force = false): StoredDocument<T> {
      const s = open(), key = prefix + id(document), raw = JSON.stringify({ savedAt: new Date().toISOString(), document: read(document) });
      if (raw.length > limit) throw new DocumentStoreError('too_large', `${Noun} "${name(document)}" is too large to save in the browser (${raw.length.toLocaleString('en')} of ${limit.toLocaleString('en')} characters). Export it to a file.`);
      const current = force ? stamp : s.getItem(key);
      if (current !== stamp) {
        if (current === null) throw new DocumentStoreError('missing', `${Noun} "${name(document)}" was deleted in another window.`);
        try { parse(current); } catch (cause) { throw new DocumentStoreError('invalid', `${Noun} "${name(document)}" was changed in another window, and that copy cannot be opened. ${reason(cause)}`, { cause }); }
        throw new DocumentStoreError('conflict', `${Noun} "${name(document)}" was changed in another window.`);
      }
      try { s.setItem(key, raw); }
      catch (cause) {
        if (!isQuota(cause)) throw cause;
        throw new DocumentStoreError('full', `The browser storage is full: the last changes to ${noun} "${name(document)}" are not saved. Export it to a file, then delete models or ${noun}s that you do not need.`, { cause });
      }
      changed();
      return { document, savedAt: JSON.parse(raw).savedAt, stamp: raw };
    },
    /** The saved text, even when it cannot be read, so that nothing is lost before deleting it. */
    raw: (key: string) => open().getItem(prefix + key),
    remove(key: string) { open().removeItem(prefix + key); changed(); },
    exportText: (document: T) => JSON.stringify(read(document), null, 2) + '\n',
    importText(text: string): T {
      let value: unknown;
      try { value = JSON.parse(text); } catch (cause) { throw new DocumentStoreError('invalid', `The file is not a ${noun} file: it is not valid JSON.`, { cause }); }
      try { return read(value); } catch (cause) { throw new DocumentStoreError('invalid', `The file is not a valid ${noun} file. ${reason(cause)}`, { cause }); }
    },
    /** For useSyncExternalStore together with `list`; also reacts to other windows. */
    subscribe(listener: () => void) {
      const other = (e: StorageEvent) => { if (e.key === null || e.key.startsWith(prefix)) listener(); };
      listeners.add(listener); if (typeof window !== 'undefined') window.addEventListener('storage', other);
      return () => { listeners.delete(listener); if (typeof window !== 'undefined') window.removeEventListener('storage', other); };
    },
  };
}
export type DocumentStore<T> = ReturnType<typeof createDocumentStore<T>>;

/** Offers a text as a file download. */
export function downloadText(fileName: string, text: string, type = 'application/json') {
  const url = URL.createObjectURL(new Blob([text], { type })), link = document.createElement('a');
  link.href = url; link.download = fileName; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
