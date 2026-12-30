'use client';
import { useLayoutEffect, useRef } from 'react';
import styles from './plants.module.css';

/** Asked when a link would leave a plant whose last changes the browser could not save. */
export default function LeaveDialog({ name, reason, onExport, onStay, onLeave }: { name: string; reason: string; onExport: () => void; onStay: () => void; onLeave: () => void }) {
  const box = useRef<HTMLDialogElement>(null);
  // Closing it before it is removed returns the focus to where it was.
  useLayoutEffect(() => { const el = box.current!; el.showModal(); return () => el.close(); }, []);
  return (
    <dialog ref={box} className={styles.dialog} aria-labelledby="leave-title" onCancel={(e) => { e.preventDefault(); onStay(); }}>
      <h2 id="leave-title">The last changes to “{name}” are not saved</h2><p>{reason}</p><p>Export the plant to keep them in a file. If you leave without saving, they are lost.</p>
      <div><button className={styles.primary} autoFocus onClick={onExport}>Export a copy</button><button className={styles.button} onClick={onStay}>Stay here</button><button className={styles.danger} onClick={onLeave}>Leave without saving</button></div>
    </dialog>
  );
}
