'use client';
import dynamic from 'next/dynamic';
import { useEffect, useRef, useState } from 'react';
import type { Block } from './document/contract';
import { kindsOf } from './document/kinds';
import { keepWritten, readWritten, shapeOf } from './drawingStore';
import System from './System';
import styles from './plants.module.css';

/** The desk and its shapes arrive only when a drawing is opened. */
const EquipmentDesk = dynamic(() => import('../equipment-3d/EquipmentDesk'), { ssr: false, loading: () => <System role="status">Opening the drawing</System> });

/** One unit of the plant in 3D, over the board. What it covers is `inert`: the keyboard does not go there. */
export default function UnitDrawing({ plant, block, onClose }: { plant: string; block: Block; onClose: () => void }) {
  const shape = shapeOf(block.kind)!, [{ written, problem }] = useState(() => readWritten(plant, block.id, shape)), panel = useRef<HTMLElement>(null), [opener] = useState(() => document.activeElement as HTMLElement | null);
  useEffect(() => { // The focus comes in, and goes back to the button that opened it.
    const own = panel.current; own?.focus({ preventScroll: true });
    return () => { const now = document.activeElement; if (opener?.isConnected && (!now || now === document.body || own?.contains(now))) opener.focus({ preventScroll: true }); };
  }, [opener]);
  // Escape leaves first the part that is selected in the drawing, then the drawing.
  return <section ref={panel} tabIndex={-1} className={styles.unitDrawing} aria-label={`${block.name} in 3D`} onKeyDown={(e) => { e.stopPropagation(); if (e.key === 'Escape' && !e.defaultPrevented) onClose(); }}>
    <EquipmentDesk unit={{ name: block.name, what: kindsOf(block.level)[block.kind].label, shape, written, problem, onWrite: (w) => keepWritten(plant, block.id, shape, w), onClose }} />
  </section>;
}
