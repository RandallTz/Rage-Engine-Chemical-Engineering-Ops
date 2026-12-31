'use client';
import { useEffect, useId, useImperativeHandle, useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent, type Ref } from 'react';
import type { SceneObject, Selection } from './scene';
import { Stage, type StageProps } from './stage';
import { DRAWING, type DrawingStyle } from './style';
import type { V2 } from './vector';
import type { StandardView, View } from './view';
import styles from './drawingScene.module.css';

export * from './geometry';
export { BLUEPRINT, DRAWING, SHADED, STYLES, type DrawingStyle, type StyleName } from './style';
export { STANDARD_VIEWS, type StandardView, type View } from './view';

export type SceneHandle = { fit(): void; look(view: StandardView): void; /** Three times the pixels of the screen unless another number is given. */ png(ratio?: number): Promise<Blob>; /** Lines and dimensions only, without the fill of the faces. */ svg(title: string): string };
export type DrawingSceneProps = {
  ref?: Ref<SceneHandle>; label: string; objects: readonly SceneObject[]; style?: DrawingStyle; selected?: Selection; onSelect?: (selection: Selection) => void;
  dimensions?: boolean; centers?: boolean; /** Text of a dimension, from metres. */ format?: (metres: number) => string; onDimension?: (object: string, dimension: string) => void; onView?: (view: View) => void;
};
const plain = (metres: number) => String(Number(metres.toPrecision(6)));
const LOST = 'The graphics card closed the drawing. It returns by itself in most cases; if it does not, reload the page. No picture can be saved until then.';
const KEYS = 'Arrow keys turn the view; with Shift they move it. Plus and minus change the size, 0 shows everything, 1 to 4 give the isometric, front, top and side views. N and P go through the parts and Escape leaves them.';

/** Solids drawn in a parallel view, with their dimensions, that a person can turn, move, enlarge and select. */
export default function DrawingScene({ ref, label, objects, style = DRAWING, selected = null, onSelect, dimensions = true, centers = true, format = plain, onDimension, onView }: DrawingSceneProps) {
  const box = useRef<HTMLDivElement>(null), overlay = useRef<HTMLCanvasElement>(null), stage = useRef<Stage | null>(null), fingers = useRef(new Map<number, V2>()), travel = useRef(0), help = useId();
  const [problem, setProblem] = useState<string | null>(null), [ready, setReady] = useState(false), [lost, setLost] = useState(false), gone = useRef(false);
  const props: StageProps = { objects, style, selected, dimensions, centers, format, onSelect, onDimension, onView }, latest = useRef(props);
  useEffect(() => { latest.current = props; stage.current?.update(props); });
  useEffect(() => {
    const host = box.current!; let left = false, watch: ResizeObserver | null = null, canvas: HTMLCanvasElement | null = null;
    const wheel = (e: WheelEvent) => { e.preventDefault(); const r = host.getBoundingClientRect(); stage.current?.zoom(Math.exp(-Math.max(-120, Math.min(120, e.deltaMode ? e.deltaY * 30 : e.deltaY)) * (e.ctrlKey ? 0.008 : 0.0016)), [e.clientX - r.left, e.clientY - r.top]); };
    const lost = (e: Event) => { e.preventDefault(); gone.current = true; setLost(true); setReady(false); }, back = () => { gone.current = false; setLost(false); stage.current?.draw(); setReady(true); };
    // three.js arrives only now, when a scene is on the page.
    import('./render').then(({ createRenderer }) => {
      if (left) return;
      // A canvas that gave its memory back cannot be used again, so that each start has its own.
      canvas = document.createElement('canvas'); canvas.setAttribute('aria-hidden', 'true'); canvas.addEventListener('webglcontextlost', lost); canvas.addEventListener('webglcontextrestored', back);
      const made = new Stage(createRenderer(canvas), overlay.current!, latest.current); host.prepend(canvas); stage.current = made;
      watch = new ResizeObserver(([e]) => made.resize(Math.round(e.contentRect.width), Math.round(e.contentRect.height))); watch.observe(host); host.addEventListener('wheel', wheel, { passive: false }); setReady(true);
      document.fonts?.ready.then(() => { if (!left) made.draw(); });
    }).catch(() => { if (!left) setProblem('The drawing needs WebGL, and this browser does not offer it. Turn on hardware acceleration in the settings of the browser, or open this page in another browser. The dimensions can still be read and changed.'); });
    return () => { left = true; watch?.disconnect(); host.removeEventListener('wheel', wheel); canvas?.removeEventListener('webglcontextlost', lost); stage.current?.close(); stage.current = null; canvas?.remove(); };
  }, []);
  useImperativeHandle(ref, () => {
    const open = () => { if (!stage.current) throw new Error('The drawing is not ready.'); if (gone.current) throw new Error('The drawing was lost.'); return stage.current; };
    return { fit: () => stage.current?.fit(), look: (v) => stage.current?.look(v), png: async (k) => open().png(k), svg: (t) => open().svg(t) };
  }, []);

  const where = (e: PointerEvent): V2 => { const r = box.current!.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
  const down = (e: PointerEvent) => { e.currentTarget.setPointerCapture(e.pointerId); if (!fingers.current.size) travel.current = 0; fingers.current.set(e.pointerId, where(e)); };
  const move = (e: PointerEvent) => {
    const s = stage.current, all = fingers.current, old = all.get(e.pointerId), now = where(e); if (!s) return;
    if (!old) { box.current!.dataset.over = String(s.overDimension(now)); return; }
    const dx = now[0] - old[0], dy = now[1] - old[1]; travel.current += Math.abs(dx) + Math.abs(dy); if (all.size < 2 && travel.current < 5) return;
    if (all.size === 2) {
      const other = [...all].find(([id]) => id !== e.pointerId)![1], before = Math.hypot(old[0] - other[0], old[1] - other[1]), after = Math.hypot(now[0] - other[0], now[1] - other[1]);
      s.pan(dx / 2, dy / 2); if (before > 10 && after > 10) s.zoom(after / before, [(now[0] + other[0]) / 2, (now[1] + other[1]) / 2]);
    } else if (all.size === 1) { if (e.shiftKey || e.buttons & 6) s.pan(dx, dy); else s.orbit(dx * 0.4, dy * 0.4); }
    all.set(e.pointerId, now);
  };
  const up = (e: PointerEvent) => { const at = fingers.current.get(e.pointerId); fingers.current.delete(e.pointerId); if (at && e.type === 'pointerup' && travel.current < 5 && e.button === 0) stage.current?.click(where(e)); };
  const key = (e: KeyboardEvent) => {
    const s = stage.current; if (!s || e.ctrlKey || e.metaKey || e.altKey) return;
    const arrow = ({ ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] } as Record<string, V2>)[e.key], view = ({ 1: 'isometric', 2: 'front', 3: 'top', 4: 'side' } as Record<string, StandardView>)[e.key];
    if (arrow) { if (e.shiftKey) s.pan(arrow[0] * 30, arrow[1] * 30); else s.orbit(arrow[0] * 5, arrow[1] * 5); }
    else if (e.key === '+' || e.key === '=') s.zoom(1.2); else if (e.key === '-') s.zoom(1 / 1.2); else if (e.key === '0') s.fit(); else if (view) s.look(view);
    else if (e.key === 'n' || e.key === 'N') s.step(1); else if (e.key === 'p' || e.key === 'P') s.step(-1); else if (e.key === 'Escape' && selected) onSelect?.(null); else return;
    e.preventDefault();
  };
  const object = selected && objects.find((o) => o.id === selected.object), part = object && selected.part && object.parts.find((p) => p.id === selected.part);
  return (
    <div className={styles.scene} style={{ background: style.background, '--focus': style.lines.color } as CSSProperties}>
      <div ref={box} className={styles.paper} data-lost={lost || undefined} role="application" aria-label={label} aria-describedby={help} aria-busy={!ready && !problem} tabIndex={0} onKeyDown={key} onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up} onContextMenu={(e) => e.preventDefault()}>
        <canvas ref={overlay} aria-hidden="true" />
      </div>
      {problem && <p className={styles.problem} role="alert">{problem}</p>}
      {lost && <p className={styles.problem} style={{ color: style.lines.color }} role="alert">{LOST}</p>}
      <p id={help} className={styles.hidden}>{KEYS}</p>
      <p role="status" className={styles.hidden}>{object ? `${object.name}${part ? `, ${part.name}` : ''} selected.` : ''}</p>
    </div>
  );
}
