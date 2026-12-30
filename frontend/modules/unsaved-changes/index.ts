/** Keeps edits that could not be saved from being lost when a person leaves an editor. */
import { useEffect, useRef } from 'react';
import { flushSync } from 'react-dom';

const NOT_TEXT = new Set(['button', 'checkbox', 'color', 'file', 'image', 'radio', 'range', 'reset', 'submit']);
/** Where the browser has its own undo: text fields, not radio buttons, check boxes or lists. */
export function isTextEditing(target: EventTarget | null): boolean {
  const el = target as (HTMLElement & { type?: string }) | null;
  return !!el && (el.isContentEditable || el.tagName === 'TEXTAREA' || (el.tagName === 'INPUT' && !NOT_TEXT.has(el.type ?? 'text')));
}
/** Fields that write their value when they lose the focus write it now, and React applies the edit before this returns. */
export function commitFocusedField(): HTMLElement | null {
  const el = document.activeElement as HTMLElement | null;
  if (!isTextEditing(el)) return null;
  flushSync(() => el!.blur());
  return el;
}

type Click = Pick<MouseEvent, 'button' | 'ctrlKey' | 'metaKey' | 'shiftKey' | 'altKey' | 'defaultPrevented' | 'target'>;
/** The address inside the same site to which this click leaves the page, or null. The browser itself asks about other sites. */
export function pageLeftBy(e: Click, here: string): string | null {
  if (e.defaultPrevented || e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return null;
  const link = (e.target as Element | null)?.closest?.('a[href]') as HTMLAnchorElement | null | undefined;
  if (!link || link.hasAttribute('download') || (link.target && link.target !== '_self')) return null;
  const to = new URL(link.href, here), from = new URL(here);
  return to.origin !== from.origin || (to.pathname === from.pathname && to.search === from.search) ? null : to.pathname + to.search + to.hash;
}
/** `settle` writes what is pending and says whether everything is saved. `onBlocked` receives the address of a link that was stopped.
 *  Back and Forward cannot be stopped: keep the document with `createHolder` when the editor closes. */
export function useLeaveGuard(settle: () => boolean, onBlocked: (address: string) => void) {
  const latest = useRef({ settle, onBlocked });
  useEffect(() => { latest.current = { settle, onBlocked }; });
  useEffect(() => {
    const unload = (e: BeforeUnloadEvent) => { if (!latest.current.settle()) e.preventDefault(); };
    const write = () => { latest.current.settle(); };
    const click = (e: MouseEvent) => {
      const address = pageLeftBy(e, window.location.href);
      if (address === null || latest.current.settle()) return;
      e.preventDefault(); e.stopImmediatePropagation(); latest.current.onBlocked(address);
    };
    // Back and Forward: `navigate` comes before a router removes the page; `popstate` can come after it, and is used only where `navigate` does not exist.
    const history = (window as { navigation?: EventTarget }).navigation, traverse = (e: Event) => { if ((e as Event & { navigationType?: string }).navigationType === 'traverse') write(); };
    if (history) history.addEventListener('navigate', traverse); else window.addEventListener('popstate', write);
    window.addEventListener('beforeunload', unload); window.addEventListener('pagehide', write); window.addEventListener('click', click, true);
    return () => { history?.removeEventListener('navigate', traverse); window.removeEventListener('beforeunload', unload); window.removeEventListener('pagehide', write); window.removeEventListener('popstate', write); window.removeEventListener('click', click, true); };
  }, []);
}

/** Documents that an editor could not save before it closed, kept while the page lives. The browser asks before it closes the page. */
export function createHolder<T>() {
  let rows: readonly { id: string; value: T }[] = [];
  const listeners = new Set<() => void>(), ask = (e: BeforeUnloadEvent) => e.preventDefault();
  const write = (next: typeof rows) => {
    if (typeof window !== 'undefined') { if (next.length && !rows.length) window.addEventListener('beforeunload', ask); if (!next.length && rows.length) window.removeEventListener('beforeunload', ask); }
    rows = next; listeners.forEach((f) => f());
  };
  return {
    list: () => rows,
    get: (id: string): T | null => rows.find((r) => r.id === id)?.value ?? null,
    hold: (id: string, value: T) => write([...rows.filter((r) => r.id !== id), { id, value }]),
    release: (id: string) => { if (rows.some((r) => r.id === id)) write(rows.filter((r) => r.id !== id)); },
    subscribe: (listener: () => void) => { listeners.add(listener); return () => { listeners.delete(listener); }; },
  };
}
