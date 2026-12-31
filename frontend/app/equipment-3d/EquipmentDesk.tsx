'use client';
import { useMemo, useRef, useState } from 'react';
import DrawingScene, { STYLES, type SceneHandle, type SceneObject, type Selection, type StandardView, type StyleName } from '../../modules/drawing-scene';
import { build, check, EQUIPMENT, examples, kindOf, type EquipmentKind, type Values } from '../../modules/process-equipment-3d';
import { yard } from './yard';
import styles from './equipment.module.css';

const ALL = 'all', VIEWS: [StandardView, string][] = [['isometric', 'Isometric'], ['front', 'Front'], ['top', 'Top'], ['side', 'Side']];
/** Drawings are written in millimetres. */
const mm = (metres: number) => String(Number((metres * 1000).toFixed(2))), withUnit = (metres: number) => `${mm(metres)} mm`;
type Texts = Record<string, string>;
const written = (kind: EquipmentKind): Texts => Object.fromEntries(kind.fields.map((f) => [f.key, f.unit === 'm' ? mm(f.example) : String(f.example)]));
const read = (kind: EquipmentKind, texts: Texts): Values => Object.fromEntries(kind.fields.map((f) => { const t = texts[f.key].trim().replace(',', '.'), v = /^[+-]?(\d+\.?\d*|\.\d+)$/.test(t) ? Number(t) : NaN; return [f.key, f.unit === 'm' ? v / 1000 : v]; }));
function save(blob: Blob, name: string) { const a = document.createElement('a'), url = URL.createObjectURL(blob); a.href = url; a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(url), 10000); }

export default function EquipmentDesk({ copies = 1 }: { copies?: number }) {
  const [id, setId] = useState<string>(EQUIPMENT[0].id), [texts, setTexts] = useState<Record<string, Texts>>(() => Object.fromEntries(EQUIPMENT.map((k) => [k.id, written(k)]))), [good, setGood] = useState<Record<string, Values>>(() => Object.fromEntries(EQUIPMENT.map((k) => [k.id, examples(k)])));
  const [look, setLook] = useState<StyleName>('drawing'), [dimensions, setDimensions] = useState(true), [centers, setCenters] = useState(true), [cutaway, setCutaway] = useState(true), [selected, setSelected] = useState<Selection>(null), [message, setMessage] = useState('');
  const scene = useRef<SceneHandle>(null), kind = kindOf(id);
  const problems = kind ? check(kind, read(kind, texts[kind.id]), withUnit) : [];
  const objects = useMemo<SceneObject[]>(() => { const one = kindOf(id); return one ? [{ id: one.id, name: one.name, ...build(one, good[one.id], { cutaway }) }] : yard(good, cutaway, copies); }, [id, good, cutaway, copies]);
  const object = objects.find((o) => o.id === selected?.object) ?? (kind ? objects[0] : undefined);

  // A part that is no longer drawn, such as the tubes without the cutaway, is no longer selected.
  if (selected && !objects.some((o) => o.id === selected.object && (!selected.part || o.parts.some((p) => p.id === selected.part)))) setSelected(null);

  function change(key: string, text: string) {
    if (!kind) return; const next = { ...texts[kind.id], [key]: text }, values = read(kind, next);
    setTexts({ ...texts, [kind.id]: next }); if (!check(kind, values).length) setGood({ ...good, [kind.id]: values });
  }
  function choose(next: string) { setId(next); setSelected(null); setMessage(''); }
  function restore() { if (!kind) return; setTexts({ ...texts, [kind.id]: written(kind) }); setGood({ ...good, [kind.id]: examples(kind) }); }
  const reach = (owner: string, dimension: string) => {
    if (!kind) { choose(owner.replace(/-\d+$/, '')); return; }
    const input = document.getElementById(`dimension-${dimension}`) as HTMLInputElement | null; input?.focus(); input?.select();
  };
  async function picture(type: 'png' | 'svg') {
    const name = kind?.id ?? 'equipment';
    try {
      if (type === 'png') save(await scene.current!.png(), `${name}.png`); else save(new Blob([scene.current!.svg(kind?.name ?? 'Equipment')], { type: 'image/svg+xml' }), `${name}.svg`);
      setMessage(`${name}.${type} saved.`);
    } catch (e) { setMessage(`Nothing was saved. ${e instanceof Error ? e.message : 'The picture could not be made in this browser.'}`); }
  }
  return (
    <div className={styles.desk}>
      <header className={styles.head}>
        <h1>Equipment in 3D</h1>
        <nav aria-label="Equipment" className={styles.kinds}>
          {EQUIPMENT.map((k) => <button key={k.id} aria-pressed={k.id === id} onClick={() => choose(k.id)}>{k.name}</button>)}
          <button aria-pressed={id === ALL} onClick={() => choose(ALL)}>All together</button>
        </nav>
      </header>
      <section className={styles.board} aria-label="Drawing">
        <DrawingScene ref={scene} label={kind ? `${kind.name}, three-dimensional drawing` : 'All the equipment, three-dimensional drawing'} objects={objects} style={STYLES[look]} selected={selected} onSelect={setSelected} dimensions={dimensions} centers={centers} format={mm} onDimension={reach} />
      </section>
      <div className={styles.tools} role="group" aria-label="View and picture">
        <span>{VIEWS.map(([v, name]) => <button key={v} onClick={() => scene.current?.look(v)}>{name}</button>)}<button onClick={() => scene.current?.fit()}>Fit</button></span>
        <label className={styles.style}>Style <select value={look} onChange={(e) => setLook(e.target.value as StyleName)}>{Object.entries(STYLES).map(([k, s]) => <option key={k} value={k}>{s.name}</option>)}</select></label>
        <label><input type="checkbox" checked={dimensions} onChange={(e) => setDimensions(e.target.checked)} /> Dimensions</label>
        <label><input type="checkbox" checked={centers} onChange={(e) => setCenters(e.target.checked)} /> Centre lines</label>
        <label data-off={kind ? !kind.cutaway : undefined}><input type="checkbox" checked={cutaway && kind?.cutaway !== false} disabled={kind?.cutaway === false} onChange={(e) => setCutaway(e.target.checked)} /> Cutaway</label>
        <span><button onClick={() => picture('png')}>Save PNG</button><button onClick={() => picture('svg')} title="Lines and dimensions, without the colour of the faces">Save SVG</button></span>
        <span role="status" className={styles.saved}>{message}</span>
      </div>
      <aside className={styles.panel}>
        {kind ? (
          <form onSubmit={(e) => e.preventDefault()}>
            <h2>{kind.name}</h2><p className={styles.quiet}>{kind.summary}. Example values: write yours. Lengths in millimetres.</p>
            {problems.length > 0 && <p className={styles.kept} role="status">The drawing keeps the last dimensions that can be drawn.</p>}
            {kind.fields.map((f) => { const wrong = problems.filter((p) => p.key === f.key); return (
              <div key={f.key} className={styles.field}>
                <label htmlFor={`dimension-${f.key}`}>{f.name}</label>
                <span><input id={`dimension-${f.key}`} inputMode={f.unit === 'm' ? 'decimal' : 'numeric'} autoComplete="off" value={texts[kind.id][f.key]} aria-invalid={wrong.length > 0} aria-describedby={wrong.length ? `problem-${f.key}` : undefined} onChange={(e) => change(f.key, e.target.value)} />{f.unit === 'm' && <abbr title="millimetres">mm</abbr>}</span>
                {wrong.length > 0 && <p id={`problem-${f.key}`} role="alert">{wrong.map((p) => p.message).join(' ')}</p>}
              </div>); })}
            <button type="button" className={styles.restore} onClick={restore}>Restore the example values</button>
          </form>
        ) : <><h2>All together</h2><p className={styles.quiet}>Each piece keeps the dimensions you gave it. Select one to read its dimensions, or a dimension to open it.</p></>}
        {object ? <><h3>{kind ? 'Parts' : object.name}</h3><ul className={styles.parts}>{object.parts.map((p) => { const on = selected?.object === object.id && selected.part === p.id; return <li key={p.id}><button aria-pressed={on} onClick={() => setSelected(on ? null : { object: object.id, part: p.id })}>{p.name}</button></li>; })}</ul></>
          : <ul className={styles.parts}>{objects.map((o) => <li key={o.id}><button aria-pressed={false} onClick={() => setSelected({ object: o.id })}>{o.name}</button></li>)}</ul>}
        <p className={styles.note}>Drag to turn, Shift and drag to move, wheel or pinch to enlarge. This is a picture of the dimensions you write: it sizes nothing. Flanges, bolts, supports and motor have no stated dimension and are drawn in proportion.</p>
      </aside>
    </div>
  );
}
