'use client';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { BlockDiagram, type DiagramEnd } from '../../modules/block-diagram';
import { isPending, type Finding } from './document/checks';
import { levelInside, type Plant } from './document/contract';
import { addBlock, addMaterial, connect, findBlock, move, pathTo, remove, type Point } from './document/edit';
import { blockSize, endpointOf, flagSize, isTerminal, nextMaterialPosition, nextPosition, plantDiagram, terminalId } from './plantDiagram';
import PlantPalette from './PlantPalette';
import PlantProperties from './PlantProperties';
import type { EditPlant } from './usePlantDocument';
import styles from './plants.module.css';

export type PlantView = { level: string | null; selection: string[] };
const SEVERITY = { wrong: 'To correct', missing: 'Missing', unchecked: 'Not checked', unavailable: 'Not available yet' } as const;

export default function PlantPhase({ plant, edit, undo, redo, findings, view, setView, onSubstances }: { plant: Plant; edit: EditPlant; undo: () => void; redo: () => void; findings: Finding[]; view: PlantView; setView: (view: PlantView) => void; onSubstances: () => void }) {
  const [notice, setNotice] = useState<string | null>(null), [open, setOpen] = useState(true), [drawer, setDrawer] = useState<'library' | 'properties' | null>(null);
  // In a narrow window the focus follows the drawer: into it when it opens, back to its button when it closes.
  const shown = useRef(drawer);
  useEffect(() => {
    const before = shown.current; if (before === drawer) return;
    shown.current = drawer; document.getElementById(drawer ? `plant-${drawer}` : `plant-${before}-toggle`)?.focus();
  }, [drawer]);
  // Undo can remove the level shown or the selected element.
  const level = plant.blocks.some((b) => b.id === view.level) ? view.level : null, parent = findBlock(plant, level);
  const { nodes, edges } = useMemo(() => plantDiagram(plant, level, findings), [plant, level, findings]);
  const selection = useMemo(() => view.selection.filter((id) => nodes.some((n) => n.id === id) || edges.some((e) => e.id === id)), [view.selection, nodes, edges]);
  const inside = levelInside(parent)!;
  const select = useCallback((ids: string[]) => setView({ level, selection: ids }), [level, setView]);
  const enter = useCallback((id: string | null) => { setNotice(null); setView({ level: id, selection: [] }); }, [setView]);
  const leave = (id: string | null) => { setNotice(null); const steps = pathTo(plant, level); setView({ level: id, selection: steps.filter((b) => b.parent === id).map((b) => b.id) }); };
  const join = (p: Plant, from: DiagramEnd, to: DiagramEnd) => connect(p, level, endpointOf(p, from), endpointOf(p, to));

  function add(item: string, at?: Point) {
    let id = '';
    const problem = edit((p) => {
      const role = item === 'raw_material' || item === 'product' ? item : null, size = role ? flagSize : blockSize(inside, item);
      const position: Point = at ? [at[0] - size.width / 2, at[1] - size.height / 2] : role ? nextMaterialPosition(p, role) : nextPosition(p, level);
      const made = role ? addMaterial(p, role, position) : addBlock(p, level, item, position);
      id = made.id; return made.plant;
    });
    setNotice(problem); if (!problem) select([id]);
  }
  function drop(ids: string[]) {
    const own = ids.filter((id) => !isTerminal(id));
    setNotice(own.length < ids.length ? 'A stream that crosses this level is deleted in the level above.' : null);
    if (own.length) edit((p) => remove(p, own));
  }
  const order = { wrong: 0, missing: 1, unchecked: 2, unavailable: 3 }, listed = [...findings].sort((a, b) => order[a.severity] - order[b.severity]);
  const pending = findings.filter(isPending).length, count = (s: Finding['severity']) => findings.filter((f) => f.severity === s).length, chosen = selection.length === 1 ? selection[0].replace(/^@/, '') : null;
  const place = (f: Finding) => (f.phase === 'substances' ? 'Substances' : [plant.name, ...pathTo(plant, f.level).map((b) => b.name)].join(' › '));
  function show(f: Finding) {
    if (f.phase === 'substances') { onSubstances(); return; }
    const stream = f.select && plant.streams.find((s) => s.id === f.select);
    setView({ level: f.level, selection: f.select ? [stream && stream.parent !== f.level ? terminalId(f.select) : f.select] : [] });
  }
  return (
    <div className={styles.design} onKeyDown={(e) => { if (e.key === 'Escape') setDrawer(null); }}>
      <div className={styles.drawers} role="group" aria-label="Panels">{(['library', 'properties'] as const).map((d) => <button key={d} id={`plant-${d}-toggle`} type="button" aria-expanded={drawer === d} aria-controls={`plant-${d}`} onClick={() => setDrawer(drawer === d ? null : d)}>{d === 'library' ? 'Library' : 'Properties'}</button>)}</div>
      <PlantPalette open={drawer === 'library'} level={inside} parent={parent} onAdd={add} />
      <div className={styles.centre}>
        <BlockDiagram label={`Diagram of ${parent?.name ?? plant.name}`} nodes={nodes} edges={edges} path={[{ id: null, label: plant.name }, ...pathTo(plant, level).map((b) => ({ id: b.id, label: b.name }))]}
          selection={selection} onSelect={select} onEnter={enter} onLeave={leave} onUndo={undo} onRedo={redo} onDelete={drop} onDropItem={add} onRejected={setNotice}
          onMove={(positions) => edit((p) => move(p, Object.fromEntries(Object.entries(positions).map(([id, xy]) => [isTerminal(id) ? `${id.slice(1)}@${level}` : id, xy]))), `move:${Object.keys(positions).sort().join()}`)}
          connectionProblem={(from, to) => { try { join(plant, from, to); return null; } catch (e) { return (e as { reason?: string }).reason ?? (e as Error).message; } }}
          onConnect={(from, to) => { let id = ''; setNotice(edit((p) => { const made = join(p, from, to); id = made.id; return made.plant; })); if (id) select([id]); }}
          empty={<div className={styles.start}><strong>{parent ? `${parent.name} is empty` : 'Start with the fundamental stages'}</strong><p>{!parent ? 'Add a raw material, then the stages that turn it into the product: preparation, reaction, separation and finishing.' : parent.level === 'stage' ? 'Add the operations that carry out this stage.' : 'Add the equipment that carries out this operation.'}</p></div>} />
        {notice && <p className={styles.toast} role="alert">{notice}<button className={styles.icon} aria-label="Close" onClick={() => setNotice(null)}>×</button></p>}
        <section className={styles.dock} data-open={open} aria-label="What is missing">
          <header><button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>What is missing</button><span>{pending ? `${pending} to complete or correct` : 'All data are given'}{count('unchecked') ? `, ${count('unchecked')} not checked` : ''}{count('unavailable') ? `, ${count('unavailable')} not available yet` : ''}</span></header>
          {open && <ul>{listed.map((f) => <li key={f.id}><button type="button" onClick={() => show(f)}><span data-severity={f.severity}>{SEVERITY[f.severity]}</span><strong>{f.subject}</strong><span>{f.message}</span><small>{place(f)}</small></button></li>)}</ul>}
        </section>
      </div>
      <aside id="plant-properties" tabIndex={-1} className={styles.properties} data-open={drawer === 'properties'} aria-label="Properties">
        <PlantProperties plant={plant} edit={edit} level={level} selected={chosen} count={selection.length} onEnter={enter} onDeleted={() => (chosen && chosen !== level ? select([]) : leave(parent?.parent ?? null))} />
      </aside>
    </div>
  );
}
