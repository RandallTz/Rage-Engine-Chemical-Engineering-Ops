'use client';
import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import { drawable, extent, nearest, path, step, ticks, values, type Hit, type Mark, type Point, type Series } from './scale';
import styles from './lineChart.module.css';

export type { Mark, Series } from './scale';
export type Axis = { label: string; /** Forces the limits, for example [0, 1] for a fraction. */ range?: [number, number] };
export type LineChartProps = { label: string; x: Axis; y: Axis; series: readonly Series[]; marks?: readonly Mark[]; height?: number; format?: (value: number) => string };

const DASH = { solid: undefined, dashed: '9 6', dotted: '1.5 6', none: undefined } as const, plain = (v: number) => Number(v.toPrecision(5)).toLocaleString('en', { maximumFractionDigits: 8 });
const tick = (v: number) => (v !== 0 && (Math.abs(v) >= 1e6 || Math.abs(v) < 1e-4) ? v.toExponential(1) : v.toLocaleString('en', { maximumFractionDigits: 8 }));

/** Lines on one pair of axes, with the value under the pointer or the arrow keys. */
export default function LineChart({ label, x, y, series, marks = [], height = 340, format = plain }: LineChartProps) {
  const box = useRef<HTMLDivElement>(null), [width, setWidth] = useState(640), [hit, setHit] = useState<Hit | null>(null), help = useId();
  useEffect(() => {
    const watch = new ResizeObserver(([entry]) => setWidth(Math.max(240, Math.round(entry.contentRect.width))));
    watch.observe(box.current!); return () => watch.disconnect();
  }, []);
  const xs = useMemo(() => (x.range ? ticks(...x.range, width < 420 ? 4 : 5) : ticks(...extent(values(series, marks, 0)), width < 420 ? 3 : 6)), [series, marks, x.range, width]);
  const ys = useMemo(() => ticks(...(y.range ?? extent(values(series, marks, 1))), 5), [series, marks, y.range]);
  const left = 14 + Math.max(...ys.map((v) => tick(v).length)) * 7.6, right = 16, top = 30, bottom = 46, w = width - left - right, h = height - top - bottom;
  const at = ([a, b]: Point): Point => [left + ((a - xs[0]) / (xs.at(-1)! - xs[0])) * w, top + (1 - (b - ys[0]) / (ys.at(-1)! - ys[0])) * h];
  // New data can have fewer points than the one that was read.
  const held = hit && series[hit.series]?.points[hit.index], read = drawable(held) ? held : null, [hx, hy] = read ? at(read) : [0, 0];
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === 'Escape') { setHit(null); return; }
    const by = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : null, turn = e.key === 'ArrowDown' ? 1 : e.key === 'ArrowUp' ? -1 : null;
    if (by) setHit((old) => step(series, read ? old : null, by));
    else if (turn) setHit((old) => { const next = ((read && old ? old.series : turn > 0 ? -1 : series.length) + turn + series.length) % series.length; return step(series, { series: next, index: -1 }, 1); });
    else return;
    e.preventDefault();
  };
  return (
    <figure className={styles.chart}>
      {(series.length > 1 || series[0]?.line === 'dashed') && <ul className={styles.legend} aria-hidden="true">{series.map((s) => <li key={s.id}><svg width="34" height="12"><path d="M1 6H33" className={styles.line} style={{ stroke: s.color }} strokeDasharray={DASH[s.line ?? 'solid']} strokeOpacity={s.line === 'none' ? 0 : 1} />{s.marks && <circle cx="17" cy="6" r="4" className={styles.dot} style={{ fill: s.color }} />}</svg>{s.label}</li>)}</ul>}
      <div ref={box} className={styles.box} style={{ height }}>
        <svg width={width} height={height} role="group" aria-label={label} aria-describedby={help} tabIndex={0} onKeyDown={onKeyDown} onBlur={() => setHit(null)} onPointerLeave={() => setHit(null)}
          onPointerMove={(e) => { const r = e.currentTarget.getBoundingClientRect(); setHit(nearest(series, at, [e.clientX - r.left, e.clientY - r.top])); }}>
          <text x={left} y={14} className={styles.title}>{y.label}</text>
          {ys.map((v) => <g key={v}><path d={`M${left} ${at([xs[0], v])[1]}H${left + w}`} className={styles.grid} /><text x={left - 8} y={at([xs[0], v])[1] + 4} textAnchor="end">{tick(v)}</text></g>)}
          {xs.map((v) => <text key={v} x={at([v, ys[0]])[0]} y={top + h + 18} textAnchor="middle">{tick(v)}</text>)}
          <path d={`M${left} ${top + h}H${left + w}`} className={styles.axis} /><text x={left + w} y={height - 6} textAnchor="end" className={styles.title}>{x.label}</text>
          {series.map((s) => <g key={s.id} style={{ color: s.color }}>{s.line !== 'none' && <path d={path(s.points, at)} className={styles.line} style={{ stroke: s.color }} strokeDasharray={DASH[s.line ?? 'solid']} />}
            {s.marks && s.points.map((p, i) => { if (!drawable(p)) return null; const [cx, cy] = at(p); return <circle key={i} cx={cx} cy={cy} r="4" className={styles.dot} style={{ fill: s.color }} />; })}</g>)}
          {marks.filter((m) => drawable([m.x, m.y])).map((m) => { const [cx, cy] = at([m.x, m.y]), end = cx > left + w / 2; return <g key={`${m.label}:${m.x}`}><circle cx={cx} cy={cy} r="6" className={styles.mark} /><text x={cx + (end ? -11 : 11)} y={cy + (cy < top + 24 ? 22 : -10)} textAnchor={end ? 'end' : 'start'} className={styles.name}>{m.label}</text></g>; })}
          {read && <g className={styles.cross}><path d={`M${hx} ${top}V${top + h}M${left} ${hy}H${left + w}`} /><circle cx={hx} cy={hy} r="5" /></g>}
        </svg>
        {hit && read && <div className={styles.tip} style={{ top: Math.max(0, hy - 66), ...(hx > width / 2 ? { right: width - hx + 12 } : { left: hx + 12 }) }}><strong>{series[hit.series].label}</strong><span>{x.label}: {format(read[0])}</span><span>{y.label}: {format(read[1])}</span></div>}
      </div>
      <p id={help} className={styles.hidden}>Use the left and right arrow keys to read the points, and the up and down keys to change the line.</p>
      <p role="status" className={styles.hidden}>{hit && read ? `${series[hit.series].label}. ${x.label}: ${format(read[0])}. ${y.label}: ${format(read[1])}.` : ''}</p>
    </figure>
  );
}
