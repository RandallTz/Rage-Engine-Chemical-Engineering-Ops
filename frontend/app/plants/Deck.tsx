'use client';
import { useLayoutEffect, useRef, type ReactNode } from 'react';
import styles from './plants.module.css';

type Place = { id: string; title: string; onOpen: () => void };
/** A level above the one shown: how to go back to it, and everything that is beside the way taken, in the order of the flow. */
export type SheetBelow = Place & { beside: (Place & { current: boolean })[]; next: Place | null };
/** Sheets piled one on another. `depth` grows as the person goes further in: a deeper sheet rises over the last one. */
export default function Deck({ below, depth, label, children }: { below: SheetBelow[]; depth: number; label: string; children: ReactNode }) {
  const sheet = useRef<HTMLElement>(null), last = useRef<{ depth: number; label: string } | null>(null);
  useLayoutEffect(() => {
    const before = last.current, el = sheet.current!; last.current = { depth, label };
    if (!before || (before.depth === depth && before.label === label)) return;
    if (document.activeElement === document.body) el.focus({ preventScroll: true });
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    el.animate(depth >= before.depth ? [{ transform: 'translateY(55%)' }, { transform: 'none' }] : [{ transform: 'translateY(-32px)' }, { transform: 'none' }], { duration: depth >= before.depth ? 380 : 220, easing: 'cubic-bezier(.2,.8,.2,1)' });
  }, [depth, label]);
  return (
    <div className={styles.deck}>
      {below.length > 0 && <nav className={styles.below} aria-label="Where you are in the plant">{below.map((s, i) => <div key={s.id} data-last={i === below.length - 1}>
        <button type="button" className={styles.up} onClick={s.onOpen} aria-label={`Back to ${s.title}`}><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M9 2L3 8L9 14M3 8H14" /></svg><span>Back to {s.title}</span></button>
        <ol>{s.beside.map((b) => <li key={b.id}><button type="button" aria-current={b.current ? 'true' : undefined} onClick={b.onOpen}>{b.title}</button></li>)}</ol>
        {s.next && <button type="button" className={styles.onward} onClick={s.next.onOpen}><span>Next: {s.next.title}</span><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M7 2L13 8L7 14M13 8H2" /></svg></button>}
      </div>)}</nav>}
      <section ref={sheet} tabIndex={-1} className={styles.sheet} aria-label={label}>{children}</section>
    </div>
  );
}
