'use client';
import { useEffect, useMemo, useRef, useState } from 'react';
import type { DiagramNode, DiagramView } from '../../modules/block-diagram';
import FormulaLatex from '../components/FormulaLatex';
import EquationRows from '../models/EquationRows';
import { type EquationFamily, type EquationRow } from '../models/equationWorkbench';
import { paperClass } from '../../modules/whiteboard';
import type { Block, Plant } from './document/contract';
import { childrenOf } from './document/edit';
import { balancesOf, developmentOf, FAMILIES, legendOf, type UnitModel, type UnitModelState, type useUnitModels } from './engine/model';
import System from './System';
import styles from './plants.module.css';

type Models = ReturnType<typeof useUnitModels>;
const WIDTH = 430, GAP = 26, DROP = 84;
export type ModelCard = { block: Block; x: number; y: number; from: [number, number] };
/** One card under each element, in the order of the drawing and never one over another. */
export function modelCards(nodes: DiagramNode[], blocks: Block[]): ModelCard[] {
  const rows = nodes.flatMap((n) => { const block = blocks.find((b) => b.id === n.id); return block ? [{ block, node: n, middle: n.position[0] + n.width / 2 }] : []; }).sort((a, b) => a.middle - b.middle);
  if (!rows.length) return [];
  const y = Math.max(...nodes.map((n) => n.position[1] + n.height)) + DROP; let edge = -Infinity;
  const xs = rows.map((r) => { const x = Math.max(r.middle - WIDTH / 2, edge); edge = x + WIDTH + GAP; return x; }), shift = xs.reduce((sum, x, i) => sum + x + WIDTH / 2 - rows[i].middle, 0) / rows.length;
  return rows.map((r, i) => ({ block: r.block, x: Math.round(xs[i] - shift), y, from: [r.middle, r.node.position[1] + r.node.height] }));
}
export const unitsInside = (plant: Plant, block: Block): Block[] => (block.level === 'equipment' ? [block] : childrenOf(plant, block.id).flatMap((b) => unitsInside(plant, b)));

const Equation = ({ row }: { row: EquationRow }) => <div className={styles.equation} data-equation={row.id}><FormulaLatex latex={String.raw`\displaystyle ${row.latex}`} lectura={row.title} /></div>;
function UnitCard({ state, retry, onRead }: { state: UnitModelState | null; retry: () => void; onRead: () => void }) {
  if (!state) return <System role="status">Reading its equations from the Engine</System>;
  if (!state.model) return <><System state="wrong" block>{state.error}</System><button type="button" className={styles.link} onClick={retry}>Try again</button></>;
  const m = state.model, vessel = m.volumes[0].id, groups = FAMILIES.slice(0, 2).map((f) => ({ ...f, rows: balancesOf(m, f.id, vessel) })).filter((g) => g.rows.length), legend = legendOf(m, groups[0]?.rows ?? []);
  return <><p>{m.title}</p>{groups.map((g) => <section key={g.id}><h4>{g.label} balance</h4>{g.rows.map((r) => <Equation key={r.id} row={r} />)}</section>)}
    {legend.length > 0 && <dl>{legend.map((l) => <div key={l.latex}><dt><FormulaLatex latex={l.latex} lectura={l.text} /></dt><dd>{l.text}, {l.unit}</dd></div>)}</dl>}
    <button type="button" className={styles.button} onClick={onRead}>Read the whole model</button></>;
}
/** The equations of each unit under its drawing, tied to it by a line. */
export function ModelCards({ plant, cards, view, models, front, aim, onRead, onOpen }: { plant: Plant; cards: ModelCard[]; view: DiagramView; models: Models; front: boolean; /** The unit to bring near. */ aim: { id: string; turn: number } | null; onRead: (block: string) => void; onOpen: (level: string) => void }) {
  const layer = useRef<HTMLDivElement>(null), { show } = view, places = JSON.stringify(cards.map((c) => [c.block.id, c.x, c.y, c.from[1]]));
  useEffect(() => { // Coming to the front, the sheet is seen whole; a unit chosen in the list is seen near.
    if (!front) return;
    const rows = JSON.parse(places) as [string, number, number, number][], one = aim && rows.find(([id]) => id === aim.id); if (!rows.length) return;
    const x = Math.min(...rows.map((r) => r[1])), top = Math.min(...rows.map((r) => r[3])) - 230, tall = (id: string) => layer.current?.querySelector<HTMLElement>(`[data-model="${CSS.escape(id)}"]`)?.offsetHeight ?? 420;
    if (one) show({ x: one[1] - 10, y: one[2] - 170, width: WIDTH + 20, height: tall(one[0]) + 185 });
    else show({ x, y: top, width: Math.max(...rows.map((r) => r[1])) + WIDTH - x, height: rows[0][2] - top + 420 });
  // eslint-disable-next-line react-hooks/exhaustive-deps -- `show` changes with each movement of the drawing, which must not bring it back.
  }, [front, places, aim]);
  return (
    <div ref={layer} className={styles.modelLayer} data-front={front} data-sheet="model" style={{ transform: `translate(${view.x}px, ${view.y}px) scale(${view.zoom})` }}>
      <svg aria-hidden="true">{cards.map((c) => <path key={c.block.id} d={`M${c.from[0]} ${c.from[1] + 44}V${c.y - 20}H${c.x + WIDTH / 2}V${c.y}`} />)}</svg>
      {cards.map(({ block, x, y }) => <article key={block.id} data-model={block.id} aria-label={`Model of ${block.name}`} style={{ left: x, top: y, width: WIDTH }}><h3>{block.name}</h3>
        {block.level !== 'equipment' ? <Inside plant={plant} block={block} models={models} onOpen={onOpen} /> : block.template ? <UnitCard state={models.of(block.template)} retry={models.retry} onRead={() => onRead(block.id)} /> : <p>It has no equations yet. Choose its published unit in the data of the equipment.</p>}</article>)}
    </div>
  );
}
function Inside({ plant, block, models, onOpen }: { plant: Plant; block: Block; models: Models; onOpen: (level: string) => void }) {
  const units = unitsInside(plant, block);
  return <>{units.length ? <ul>{units.map((u) => <li key={u.id}><strong>{u.name}</strong><span>{!u.template ? 'No equations yet' : models.of(u.template)?.model?.title ?? (models.of(u.template)?.error ? 'Not available now' : 'Reading')}</span></li>)}</ul> : <p>It has no equipment yet, so it has no equations.</p>}<button type="button" className={styles.button} onClick={() => onOpen(block.id)}>Open {block.name}</button></>;
}
/** The list beside the model sheet: each unit leads to its equations. */
export function ModelIndex({ plant, blocks, models, onAim, onRead }: { plant: Plant; blocks: Block[]; models: Models; onAim: (id: string) => void; onRead: (id: string) => void }) {
  return <div className={styles.modelIndex}><p>The equations that the Engine deduced for each unit, from the fundamental laws.</p>{blocks.length ? <ul>{blocks.map((b) => { const m = b.template ? models.of(b.template)?.model : null, inside = unitsInside(plant, b).filter((u) => u.template).length;
    return <li key={b.id}><button type="button" onClick={() => onAim(b.id)}><strong>{b.name}</strong><small>{b.level !== 'equipment' ? `${inside} ${inside === 1 ? 'unit' : 'units'} with equations` : m ? m.title : b.template ? (models.of(b.template)?.error ? 'Not available now' : 'Reading') : 'No equations yet'}</small></button>{m && <button type="button" className={styles.link} onClick={() => onRead(b.id)}>Read all</button>}</li>; })}</ul> : <p>Nothing is drawn here yet.</p>}</div>;
}

const kindOf = (r: EquationRow) => ({ balance: 'Conservation law', constraint: 'Condition', constitutive: 'Constitutive relation' }[r.kind] ?? 'Definition or relation') + (r.dependent ? ', a consequence of the others' : '');
/** The complete development of one unit, with the rows of the Engine. */
export function ModelReader({ name, model, onClose }: { name: string; model: UnitModel; onClose: () => void }) {
  const [family, setFamily] = useState<EquationFamily>('matter'), [volume, setVolume] = useState(model.volumes[0].id), panel = useRef<HTMLElement>(null), [open, setOpen] = useState(false);
  const sections = useMemo(() => developmentOf(model, family, volume), [model, family, volume]), titles = useMemo(() => new Map(model.report.equations.map((e) => [e.id, e.title])), [model]);
  const rows = (list: EquationRow[]) => list.map((r) => ({ id: r.id, title: r.title, latex: r.latex, description: kindOf(r), derivation: { ...r.derivation, inputTitles: r.derivation.inputIds.map((id) => titles.get(id) ?? id) } })), assumed = model.assumptions.filter((a) => a.family === family && (a.volume === null || a.volume === volume)), label = FAMILIES.find((f) => f.id === family)!.label;
  useEffect(() => { // The focus comes in, and goes back to the button that opened it.
    const opener = document.activeElement as HTMLElement | null, own = panel.current; own?.focus({ preventScroll: true });
    return () => { const now = document.activeElement; if (opener?.isConnected && (!now || now === document.body || own?.contains(now))) opener.focus({ preventScroll: true }); };
  }, []);
  return (
    <section ref={panel} tabIndex={-1} className={`${styles.reader} ${paperClass}`} data-paper="graph" aria-label={`Whole model of ${name}`} onKeyDown={(e) => { if (e.key === 'Escape') { e.stopPropagation(); onClose(); } }}>
      <header><div><h2>{name}</h2><p>{model.title}. {model.summary}</p></div><button type="button" className={styles.button} onClick={onClose}>Back to the board</button></header>
      <div className={styles.readerTabs}><nav aria-label="Families">{FAMILIES.map((f) => <button key={f.id} type="button" aria-current={family === f.id ? 'true' : undefined} onClick={() => setFamily(f.id)}>{f.label}</button>)}</nav>
        {model.volumes.length > 1 && <label>Region<select value={volume} onChange={(e) => setVolume(e.target.value)}>{model.volumes.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}</select></label>}</div>
      <div key={`${family}/${volume}`} className={styles.readerPage}>
        <h3>What it assumes</h3>{assumed.length ? <ul>{assumed.map((a, i) => <li key={i}>{a.text}</li>)}</ul> : <p>No assumption of this family is recorded in this region.</p>}
        <h3>Where it starts</h3>{sections.roots.length ? <EquationRows label={`${label}, fundamental laws`} steps={rows(sections.roots)} /> : <p>No law of this family starts in this region.</p>}
        {sections.steps.length > 0 && <><h3>How it is reached</h3><details className={styles.steps} open={open} onToggle={(e) => setOpen(e.currentTarget.open)}><summary>{sections.steps.length} intermediate equations, step by step</summary>{open && <EquationRows label={`${label}, steps`} steps={rows(sections.steps)} />}</details></>}
        <h3>The model used</h3>{sections.result.length ? <EquationRows label={`${label}, model used`} steps={rows(sections.result)} /> : <p>No equation of this family remains in this region.</p>}
        {sections.shared.length > 0 && <><h3>What joins it to the rest of the unit</h3><p>Given data, ports and relations between regions. They belong to the whole unit, so they are the same in every region.</p><EquationRows label={`${label}, whole unit`} steps={rows(sections.shared)} /></>}
        {model.limits.length > 0 && <><h3>What it does not cover</h3><ul>{model.limits.map((l) => <li key={l}>{l}</li>)}</ul></>}
      </div>
    </section>
  );
}
