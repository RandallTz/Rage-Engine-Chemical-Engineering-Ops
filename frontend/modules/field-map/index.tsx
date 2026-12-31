'use client';
import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import { cellAt, centres, colour, contours, isValue, labelPlaces, levels, limits, plotSize, range, type FieldAxis, type Point, type Scale, type Values } from './field';
import styles from './fieldMap.module.css';

export type { FieldAxis, Scale, Values } from './field';
export type FieldMapProps = {
  /** What the map shows, for example "Temperature". */ label: string; unit: string;
  x: FieldAxis; y: FieldAxis; values: Values;
  /** `diverging` is for a signed quantity: zero has the neutral colour. */ scale?: Scale;
  /** Forces the limits of the colours, for example to compare several instants. Values outside take the colour of the end. */ range?: [number, number];
  /** About how many contour lines; 0 draws none. */ lines?: number;
  /** Marks the row or column that a profile shows. */ cut?: { along: 'x' | 'y'; at: number };
  /** Called with the cell that the reader chooses by a click or with Enter. */ onPick?: (cell: { i: number; j: number }) => void;
  format?: (value: number) => string;
};
const plain = (v: number) => (v !== 0 && (Math.abs(v) >= 1e6 || Math.abs(v) < 1e-3) ? v.toExponential(3) : Number(v.toPrecision(5)).toLocaleString('en', { maximumFractionDigits: 8 }));
const LEFT = 58, TOP = 10, BOTTOM = 44, BAR = 106;

/** A field on a rectangular mesh: one colour for each cell, contour lines, a scale, and the value under the pointer or the arrow keys. */
export default function FieldMap({ label, unit, x, y, values, scale = 'sequential', range: fixed, lines = 8, cut, onPick, format = plain }: FieldMapProps) {
  const box = useRef<HTMLDivElement>(null), canvas = useRef<HTMLCanvasElement>(null), help = useId(), bar = useId();
  const [width, setWidth] = useState(720), [cell, setCell] = useState<{ i: number; j: number } | null>(null);
  useEffect(() => {
    const watch = new ResizeObserver(([entry]) => setWidth(Math.max(280, Math.round(entry.contentRect.width))));
    watch.observe(box.current!); return () => watch.disconnect();
  }, []);
  const cx = useMemo(() => centres(x.edges), [x.edges]), cy = useMemo(() => centres(y.edges), [y.edges]);
  const [least, most] = fixed ?? [];
  const found = useMemo<[number, number] | null>(() => { const own = range(values); return own && least !== undefined && most !== undefined ? [least, most] : own; }, [values, least, most]), ends = found && limits(found, scale);
  const isolines = useMemo(() => (found ? contours(cx, cy, values, levels(found[0], found[1], lines)) : []), [found, cx, cy, values, lines]);
  const size = plotSize(x.edges, y.edges, width - LEFT - BAR, 90, 520), w = size.width, h = size.height;
  const x0 = x.edges[0], x1 = x.edges[x.edges.length - 1], y0 = y.edges[0], y1 = y.edges[y.edges.length - 1];
  const at = ([a, b]: Point): Point => [((a - x0) / (x1 - x0)) * w, (1 - (b - y0) / (y1 - y0)) * h];
  const places = labelPlaces(isolines, at, [w, h]);
  useEffect(() => {
    const target = canvas.current, context = target?.getContext('2d');
    if (!target || !context) return;
    const dense = window.devicePixelRatio || 1, wide = Math.max(1, Math.round(w * dense)), high = Math.max(1, Math.round(h * dense));
    target.width = wide; target.height = high;
    if (!found) return;
    const picture = context.createImageData(wide, high), shown = limits(found, scale);
    // Each pixel takes the colour of the cell that holds its centre; the values are not smoothed.
    const column = Array.from({ length: wide }, (_, p) => cellAt(x.edges, x0 + ((p + 0.5) / wide) * (x1 - x0))!), row = Array.from({ length: high }, (_, p) => cellAt(y.edges, y1 - ((p + 0.5) / high) * (y1 - y0))!);
    const colours = values.map((r) => r.map((v) => (isValue(v) ? colour(v, shown, scale) : null)));
    for (let q = 0; q < high; q++) for (let p = 0; p < wide; p++) {
      const rgb = colours[column[p]]?.[row[q]], k = 4 * (q * wide + p);
      if (rgb) { picture.data[k] = rgb[0]; picture.data[k + 1] = rgb[1]; picture.data[k + 2] = rgb[2]; picture.data[k + 3] = 255; }
    }
    context.putImageData(picture, 0, 0);
  }, [found, scale, values, x.edges, y.edges, w, h, x0, x1, y0, y1]);

  const read = cell && cell.i < cx.length && cell.j < cy.length ? cell : null, value = read ? values[read.i]?.[read.j] : null;
  const words = read ? `${x.label}: ${format(cx[read.i])}. ${y.label}: ${format(cy[read.j])}. ${label}: ${isValue(value) ? `${format(value)} ${unit}` : 'no value'}.` : '';
  const pointer = (clientX: number, clientY: number, area: Element) => {
    const r = area.getBoundingClientRect(), i = cellAt(x.edges, x0 + ((clientX - r.left) / r.width) * (x1 - x0)), j = cellAt(y.edges, y1 - ((clientY - r.top) / r.height) * (y1 - y0));
    return i === null || j === null ? null : { i, j };
  };
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === 'Escape') { setCell(null); return; }
    if (e.key === 'Enter' && read && onPick) { onPick(read); e.preventDefault(); return; }
    const move = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowDown: [0, -1], ArrowUp: [0, 1] }[e.key];
    if (!move) return;
    const step = e.shiftKey ? 10 : 1, clamp = (v: number, n: number) => Math.min(n - 1, Math.max(0, v));
    setCell(read ? { i: clamp(read.i + move[0] * step, cx.length), j: clamp(read.j + move[1] * step, cy.length) } : { i: cx.length >> 1, j: cy.length >> 1 });
    e.preventDefault();
  };
  const ticks = (low: number, high: number, count: number) => [low, ...levels(low, high, count).filter((v) => v - low > (high - low) * 0.09 && high - v > (high - low) * 0.09), high];
  const [px, py] = read ? at([cx[read.i], cy[read.j]]) : [0, 0], barHeight = Math.min(h, 320);
  const marked = cut && (cut.along === 'x' ? at([x0, cut.at])[1] : at([cut.at, y0])[0]);
  return (
    <figure className={styles.field}>
      <div ref={box} className={styles.box} style={{ height: TOP + h + BOTTOM }}>
        <canvas ref={canvas} className={styles.cells} style={{ left: LEFT, top: TOP, width: w, height: h }} aria-hidden="true" />
        <svg width={width} height={TOP + h + BOTTOM} role="group" aria-label={`${label}, ${unit}`} aria-describedby={help} tabIndex={0} onKeyDown={onKeyDown} onBlur={() => setCell(null)}>
          <g transform={`translate(${LEFT} ${TOP})`}>
            {isolines.map((line) => <path key={line.level} className={styles.line} d={line.segments.map(([a, b]) => { const p = at(a), q = at(b); return `M${p[0].toFixed(1)} ${p[1].toFixed(1)}L${q[0].toFixed(1)} ${q[1].toFixed(1)}`; }).join('')} />)}
            {places.map(({ level, place }) => <text key={level} x={place[0]} y={place[1] + 4} textAnchor="middle" className={styles.level}>{format(level)}</text>)}
            {marked !== undefined && <path className={styles.cut} d={cut!.along === 'x' ? `M0 ${marked}H${w}` : `M${marked} 0V${h}`} />}
            <rect width={w} height={h} className={styles.frame} />
            {ticks(x0, x1, w < 260 ? 2 : 5).map((v) => <g key={v} transform={`translate(${at([v, y0])[0]} ${h})`}><path d="M0 0V5" className={styles.tick} /><text y="18" textAnchor="middle">{format(v)}</text></g>)}
            {ticks(y0, y1, h < 160 ? 2 : 5).map((v) => <g key={v} transform={`translate(0 ${at([x0, v])[1]})`}><path d="M0 0H-5" className={styles.tick} /><text x="-8" y="4" textAnchor="end">{format(v)}</text></g>)}
            <text x={w} y={h + 36} textAnchor="end" className={styles.title}>{x.label}</text><text x={0} y={h + 36} className={styles.title}>↑ {y.label}</text>
            {read && <g className={styles.cross}><path d={`M${px} 0V${h}M0 ${py}H${w}`} /><circle cx={px} cy={py} r="5" /></g>}
            <rect width={w} height={h} fill="transparent" style={{ cursor: onPick ? 'crosshair' : 'default' }} onPointerMove={(e) => setCell(pointer(e.clientX, e.clientY, e.currentTarget))} onPointerLeave={() => setCell(null)} onClick={(e) => { const chosen = pointer(e.clientX, e.clientY, e.currentTarget); if (chosen) onPick?.(chosen); }} />
          </g>
          {found && ends && <g transform={`translate(${LEFT + w + 22} ${TOP})`} aria-hidden="true">
            <defs><linearGradient id={bar} x1="0" y1="1" x2="0" y2="0">{Array.from({ length: 25 }, (_, k) => <stop key={k} offset={k / 24} stopColor={`rgb(${colour(ends[0] + ((ends[1] - ends[0]) * k) / 24, ends, scale).join(' ')})`} />)}</linearGradient></defs>
            <rect width="14" height={barHeight} fill={`url(#${bar})`} />
            {(ends[1] > ends[0] ? ticks(ends[0], ends[1], barHeight < 160 ? 3 : 6) : [ends[0]]).map((v) => { const p = ends[1] > ends[0] ? (1 - (v - ends[0]) / (ends[1] - ends[0])) * barHeight : barHeight / 2; return <g key={v}><path d={`M14 ${p}H18`} className={styles.tick} /><text x="22" y={p + 4}>{format(v)}</text></g>; })}
            <text y={barHeight + 22} className={styles.title}>{unit}</text>
          </g>}
        </svg>
        {read && <div className={styles.tip} style={{ top: Math.max(0, TOP + py - 74), ...(px > w / 2 ? { right: width - LEFT - px + 12 } : { left: LEFT + px + 12 }) }}><strong>{isValue(value) ? `${format(value)} ${unit}` : 'No value'}</strong><span>{x.label}: {format(cx[read.i])}</span><span>{y.label}: {format(cy[read.j])}</span></div>}
      </div>
      {!found && <p role="status">There is no value to draw.</p>}
      {!size.toScale && <p className={styles.note}>The body is drawn out of proportion so that both directions can be read.</p>}
      <p id={help} className={styles.hidden}>Use the arrow keys to read the cells, with Shift to move ten cells.{onPick ? ' Press Enter to choose a cell.' : ''}</p>
      <p role="status" className={styles.hidden}>{words}</p>
    </figure>
  );
}
