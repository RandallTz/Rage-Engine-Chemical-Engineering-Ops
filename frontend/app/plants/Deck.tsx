'use client';
import { useLayoutEffect, useRef, type ReactNode } from 'react';
import styles from './plants.module.css';

/** A sheet that is under the current one. Its edge stays in sight and brings it back. */
export type SheetBelow = { id: string; title: string; detail: ReactNode; onOpen: () => void };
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
      {below.length > 0 && <nav className={styles.below} aria-label="Sheets below">{below.map((s, i) => <button key={s.id} type="button" onClick={s.onOpen} style={{ marginInline: `calc(var(--step) * ${below.length - i})` }} aria-label={`Back to ${s.title}`}><strong>{s.title}</strong><span>{s.detail}</span></button>)}</nav>}
      <section ref={sheet} tabIndex={-1} className={styles.sheet} aria-label={label}>{children}</section>
    </div>
  );
}
