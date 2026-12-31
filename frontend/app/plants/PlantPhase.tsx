'use client';
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type RefObject } from 'react';
import { BlockDiagram, type DiagramEnd, type DiagramView } from '../../modules/block-diagram';
import { isTextEditing } from '../../modules/unsaved-changes';
import { addSheet, BoardTools, dropMarks, FIRST_PENCIL, newId, paperClass, putMark, saveImage, SheetMarks, shrink, updateSheet, Whiteboard, type Mark } from '../../modules/whiteboard';
import { isPending, type Finding } from './document/checks';
import { levelInside, type Plant } from './document/contract';
import { addBlock, addMaterial, childrenOf, connect, findBlock, follow, move, pathTo, remove, rootStream, type Point } from './document/edit';
import { blockSize, clearProducts, endpointOf, flagSize, isTerminal, nextMaterialPosition, nextPosition, plantDiagram, terminalId, tidy } from './plantDiagram';
import { CheckProblem, Failure, progress, Proposals, RunButton, RunState, type Calculation } from './Calculation';
import MaterialTable from './MaterialTable';
import { modelCards, ModelCards, ModelIndex, ModelReader, unitsInside } from './ModelSheet';
import { useUnitModels } from './engine/model';
import Sheets from './Sheets';
import { MODEL_SHEET, PLANT_SHEET, type PlantBoard } from './useBoard';
import { Notices } from './SetupPhase';
import System from './System';
import PlantPalette from './PlantPalette';
import PlantProperties from './PlantProperties';
import type { EditPlant } from './usePlantDocument';
import { useWide } from './useWide';
import styles from './plants.module.css';

/** `data`: whether the data of the selection, or of the level when nothing is selected, are open. */
export type PlantView = { level: string | null; selection: string[]; data: boolean };
type Tray = 'add' | 'materials' | 'missing' | 'sheets';
/** Keeps the place of the drawing for what does not come from a pointer over it, such as a paste. */
function KeepView({ view, intoRef }: { view: DiagramView; intoRef: RefObject<DiagramView | null> }) { useLayoutEffect(() => { intoRef.current = view; }, [view, intoRef]); return null; }
const SEVERITY = { wrong: 'To correct', missing: 'Missing', unchecked: 'Not checked', unavailable: 'Not calculated' } as const;
const INSIDE = { stage: 'Stages', operation: 'Operations', equipment: 'Equipment' } as const, PANEL = 400, HEAD = 104;
/** The ground of the drawing: closer dots at each level further in. */
export const DOTS = { stage: 26, operation: 21, equipment: 16 } as const;

export default function PlantPhase({ board, front, setFront, plant, edit, undo, redo, findings, engine, view, setView, onEnter, onLeave, onNext, onShow }: {
  board: PlantBoard; front: string; setFront: (id: string) => void; plant: Plant; edit: EditPlant; undo: () => void; redo: () => void; findings: Finding[]; engine: Calculation; onShow: (block: string) => void;
  view: PlantView; setView: (view: PlantView) => void; onEnter: (id: string) => void; onLeave: (id: string | null) => void; onNext: () => void;
}) {
  const { level } = view, parent = findBlock(plant, level), inside = levelInside(parent)!, bare = !childrenOf(plant, level).length, empty = bare && (level !== null || !plant.materials.length);
  const wide = useWide(), [tools, setTools] = useState(true), [said, setSaid] = useState<{ level: string | null; text: string; undo?: () => void } | null>(null), [beside, setBeside] = useState(() => matchMedia('(min-width: 1180px)').matches), [tray, setTray] = useState<Tray | null>(bare ? 'add' : null), [seen, setSeen] = useState(level);
  if (seen !== level) { setSeen(level); setTray(bare ? 'add' : tray === 'add' ? null : tray); }
  const setNotice = useCallback((text: string | null, undo?: () => void) => setSaid(text === null ? null : { level, text, undo }), [level]), notice = said?.level === level ? said : null;
  const design = useRef<HTMLDivElement>(null), byHand = useRef(false), keyed = useRef(false), wanted = useRef<string | null>(null);
  useEffect(() => { if (view.data && keyed.current) document.getElementById('plant-data')?.focus({ preventScroll: true }); keyed.current = false; }, [view]); // Opened with Enter: the focus goes to the data.
  // A finding about one field leads to that field.
  useEffect(() => { const field = wanted.current; wanted.current = null; if (!field) return; const input = document.querySelector<HTMLElement>(`#plant-data [data-field="${CSS.escape(field)}"] input`); input?.focus({ preventScroll: true }); input?.scrollIntoView({ block: 'center' }); }, [view]);
  // A drawer opened by its button takes the focus, and returns it to the button when it closes.
  const shown = useRef(tray);
  useEffect(() => {
    const before = shown.current; if (before === tray) return;
    shown.current = tray; if (byHand.current) document.getElementById(tray ? 'plant-tray' : `plant-${before}-toggle`)?.focus({ preventScroll: true });
    byHand.current = false;
  }, [tray]);
  // In a wide window the box of elements stays at the left while the person draws; in a narrow one it is a drawer like the others.
  // The data take the place of the sheets, so that the drawing keeps its width.
  const piled = wide && beside && !view.data, drawer = wide && (tray === 'add' || tray === 'sheets') ? null : tray, isOpen = (id: Tray) => (wide && id === 'add' ? tools : wide && id === 'sheets' ? piled : drawer === id);
  const toggle = (next: Tray | null) => { byHand.current = true; setTray(next); };
  // Given raw materials and calculated streams, by their id in the drawing. Outdated values are not drawn.
  const { calculation, result, outdated } = engine, { nodes, edges } = useMemo(() => {
    const given = calculation?.materials, made = outdated ? undefined : result?.materials;
    return plantDiagram(plant, level, findings, (id) => {
      const m = plant.materials.find((x) => x.id === id); if (m?.role === 'raw_material') return given?.[m.composition.basis].find((c) => c.id === id) ?? null;
      const s = m ? plant.streams.find((x) => 'material' in x.to && x.to.material === id) : null, root = m ? s && rootStream(plant, s).id : id; return made?.mass.find((c) => c.id === root) ?? null;
    }, !!made);
  }, [plant, level, findings, calculation, result, outdated]);
  const selection = useMemo(() => view.selection.filter((id) => nodes.some((n) => n.id === id) || edges.some((e) => e.id === id)), [view.selection, nodes, edges]);
  const select = useCallback((ids: string[], data = true) => setView({ level, selection: ids, data: data && ids.length > 0 }), [level, setView]);
  // The sheets. Each level of the plant is a page of its own on every sheet.
  const page = level ?? '', { sheets } = board.board, plantShown = sheets.find((s) => s.id === PLANT_SHEET)?.visible ?? true, modelShown = sheets.find((s) => s.id === MODEL_SHEET)?.visible ?? false, free = sheets.find((s) => s.id === front && s.kind === 'free') ?? null, onPlant = front === PLANT_SHEET, paper = sheets.find((s) => s.id === front)?.paper ?? 'white';
  const [pencil, setPencil] = useState(FIRST_PENCIL), [mark, setMark] = useState<string | null>(null), [aim, setAim] = useState<{ id: string; turn: number } | null>(null), [reading, setReading] = useState<string | null>(null), where = useRef<DiagramView | null>(null), asked = useRef(0);
  const blocks = childrenOf(plant, level), models = useUnitModels(blocks.flatMap((b) => unitsInside(plant, b)).flatMap((b) => b.template ?? []), modelShown), cards = modelCards(nodes, blocks);
  const read = reading ? findBlock(plant, reading) : undefined, readModel = read?.template ? models.of(read.template)?.model : null;
  const bring = (id: string) => { setFront(id); setMark(null); setAim(null); if (id !== PLANT_SHEET) setView({ level, selection: [], data: false }); if (!wide) setTray(null); };
  const put = (m: Mark, group?: string) => { const wrong = free && board.change((b) => putMark(b, free.id, m), group); if (wrong) setNotice(wrong); };
  /** Puts pictures on the sheet in front; when that is not one to draw on, on the highest one that is, or on a new one. */
  async function addPictures(files: File[], at?: [number, number]) {
    const pictures = files.filter((f) => f.type.startsWith('image/')); if (!pictures.length) { if (files.length) setNotice('This file is not a picture.'); return; }
    if (!board.ready) { setNotice('The sheets are not open yet.'); return; }
    let target = free?.id ?? sheets.findLast((s) => s.kind === 'free')?.id ?? null, last = '';
    if (!target) { let made = ''; const wrong = board.change((b) => { const next = addSheet(b, null, 'Pictures'); made = next.id; return next.board; }); if (wrong) { setNotice(wrong); return; } target = made; }
    const board0 = design.current?.querySelector(`.${styles.canvas}`)?.getBoundingClientRect(), centre = at ?? (board0 && where.current?.toDrawing(board0.left + board0.width / 2, board0.top + board0.height / 2)) ?? [0, 0], zoom = where.current?.zoom ?? 1;
    for (const [i, file] of pictures.entries()) try {
      const made = await shrink(file), image = await saveImage(board.board.id, made.blob), fit = Math.min(1, 340 / zoom / Math.max(made.width, made.height)), size: [number, number] = [made.width * fit, made.height * fit]; last = newId();
      const wrong = board.change((b) => putMark(updateSheet(b, target, { visible: true }), target, { id: last, page, type: 'picture', at: [centre[0] - size[0] / 2 + i * 28, centre[1] - size[1] / 2 + i * 28], size, image, name: file.name.slice(0, 200) })); if (wrong) { setNotice(wrong); return; }
    } catch (e) { setNotice((e as Error).message); return; }
    bring(target); setPencil((p) => ({ ...p, tool: 'select' })); setMark(last);
  }
  const paste = useRef(addPictures); useLayoutEffect(() => { paste.current = addPictures; });
  useEffect(() => {
    const onPaste = (e: ClipboardEvent) => { if (e.defaultPrevented || isTextEditing(e.target) || document.querySelector('dialog[open]')) return; const files = [...e.clipboardData?.files ?? []]; if (files.length) { e.preventDefault(); void paste.current(files); } };
    window.addEventListener('paste', onPaste); return () => window.removeEventListener('paste', onPaste);
  }, []);
  const at = sheets.findIndex((s) => s.id === PLANT_SHEET), layers = (from: number, to: number) => function Layers(v: DiagramView) {
    return <>{sheets.slice(from, to).map((s) => (!s.visible || s.id === front && s.kind === 'free' || s.id === PLANT_SHEET ? null : s.id === MODEL_SHEET ? <ModelCards key={s.id} plant={plant} cards={cards} view={v} models={models} front={front === MODEL_SHEET} aim={aim} onRead={setReading} onOpen={onEnter} /> : <SheetMarks key={s.id} sheet={s} page={page} view={v} />))}
      {to === sheets.length && <KeepView view={v} intoRef={where} />}
      {to === sheets.length && free && <Whiteboard key={free.id} sheet={free} page={page} view={v} pencil={pencil} onPencil={setPencil} selected={mark} onSelect={setMark} onPut={put} onDrop={(ids, group) => { board.change((b) => dropMarks(b, free.id, ids), group); }} />}</>;
  };
  const box = free ? <BoardTools pencil={pencil} onPencil={(p) => { const chosen = free.marks.find((m) => m.id === mark); setPencil(p); if (p.tool !== pencil.tool) setMark(null); else if (chosen && 'color' in chosen && p.color !== pencil.color) put({ ...chosen, color: p.color }); }} onPictures={(files) => void addPictures(files)} />
    : front === MODEL_SHEET ? <ModelIndex plant={plant} blocks={cards.map((c) => c.block)} models={models} onAim={(id) => { setAim({ id, turn: ++asked.current }); if (!wide) setTray(null); }} onRead={setReading} /> : null;
  const pile = <Sheets plant={plant} board={board} page={page} front={front} onFront={bring} nodes={nodes} edges={edges} onSay={setNotice} />;
  const join = (p: Plant, from: DiagramEnd, to: DiagramEnd) => connect(p, level, endpointOf(p, from), endpointOf(p, to));
  const closeData = () => { setView({ level, selection: [], data: false }); (design.current?.querySelector('[role="group"][tabindex="-1"]') as HTMLElement | null)?.focus({ preventScroll: true }); };

  function add(item: string, at?: Point) {
    let id = '';
    const problem = edit((p) => {
      const role = item === 'raw_material' || item === 'product' ? item : null, size = role ? flagSize : blockSize(inside, item);
      const position: Point = at ? [at[0] - size.width / 2, at[1] - size.height / 2] : role ? nextMaterialPosition(p, role) : nextPosition(p, level);
      const made = role ? addMaterial(p, role, position) : addBlock(p, level, item, position);
      id = made.id; return at ? made.plant : follow(role || level ? made.plant : move(made.plant, clearProducts(made.plant, id)), level, selection.length === 1 ? selection[0].replace(/^@/, '') : null, id);
    });
    setNotice(problem); if (!problem) select([id], false);
  }
  function drop(ids: string[]) {
    const own = ids.filter((id) => !isTerminal(id));
    setNotice(own.length < ids.length ? 'A stream that crosses this level is deleted in the level above.' : null);
    if (own.length) edit((p) => remove(p, own));
  }
  const order = { wrong: 0, missing: 1, unchecked: 2, unavailable: 3 }, listed = findings.filter((f) => f.phase === 'plant').sort((a, b) => order[a.severity] - order[b.severity]);
  const whole = progress(listed, engine, findings.filter((f) => f.phase !== 'plant'));
  const pending = listed.filter(isPending).length, chosen = selection.length === 1 ? selection[0].replace(/^@/, '') : null;
  const place = (f: Finding) => ['Stages', ...pathTo(plant, f.level).map((b) => b.name)].join(' › ');
  function show(f: Finding) {
    const stream = f.select && plant.streams.find((s) => s.id === f.select);
    wanted.current = f.field ?? null;
    setView({ level: f.level, selection: f.select ? [stream && stream.parent !== f.level ? terminalId(f.select) : f.select] : [], data: f.select !== null });
  }
  const trays: { id: Tray; label: string; count?: number }[] = [{ id: 'add', label: free ? 'Drawing tools' : front === MODEL_SHEET ? 'Units' : `Add ${INSIDE[inside].toLowerCase()}` }, { id: 'sheets', label: 'Sheets' }, { id: 'materials', label: `Materials by ${{ stage: 'stage', operation: 'operation', equipment: 'unit' }[inside]}` }, { id: 'missing', label: 'To complete', count: pending }];
  return (
    <div ref={design} className={`${styles.design} ${paperClass}`} data-depth={inside} data-front={onPlant ? 'plant' : free ? 'free' : 'model'} data-plant-hidden={!plantShown} data-paper={paper} onKeyDown={(e) => { if (e.key !== 'Escape') return; if ((e.target as HTMLElement).closest('#plant-tray')) toggle(null); else if (view.data) closeData(); else if (drawer) toggle(null); else if (!onPlant) bring(PLANT_SHEET); }}>
      {wide && tools && <section className={styles.dock} aria-label={trays[0].label}>{box ?? <PlantPalette key={level} level={inside} parent={parent} onAdd={add} />}</section>}
      <div className={styles.work} data-data={view.data}><div className={styles.canvas} onDragOver={(e) => { if (e.dataTransfer.types.includes('Files')) { e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; } }} onDrop={(e) => { if (!e.dataTransfer.types.includes('Files')) return; e.preventDefault(); void addPictures([...e.dataTransfer.files], where.current?.toDrawing(e.clientX, e.clientY)); }}>
      <header className={styles.sheetHead}>
        <div className={styles.plate}><h2>{parent?.name ?? 'Stages'}</h2>{!onPlant && <p className={styles.onSheet}><span>{free ? 'You are drawing on' : 'You are reading'} <strong>{sheets.find((s) => s.id === front)?.name}</strong></span><button type="button" onClick={() => bring(PLANT_SHEET)}>Back to the plant</button></p>}{onPlant && <p>{!parent ? 'The plant from the raw material to the product. Double click a stage to open it.' : inside === 'operation' ? 'The operations inside this stage. Double click one to open it.' : 'The equipment that carries out this operation.'}</p>}</div>
        <div>{onPlant && <><button className={styles.button} disabled={nodes.length < 2} onClick={() => { edit((p) => move(p, tidy(p, level))); }}>Tidy up</button><button className={styles.button} aria-expanded={view.data && !selection.length} onClick={() => setView({ level, selection: [], data: !(view.data && !selection.length) })}>{parent ? `Data of ${parent.name}` : 'Data of the plant'}</button></>}</div>
      </header>
        <BlockDiagram under={layers(0, at)} over={layers(at + 1, sheets.length)} ground={onPlant || paper !== 'graph' ? { pattern: 'dots', gap: DOTS[inside] } : { pattern: 'lines', gap: 20 }} headroom={wide ? HEAD : 0} label={`Diagram of ${parent?.name ?? plant.name}`} hidePath nodes={nodes} edges={edges} path={[{ id: null, label: plant.name }, ...pathTo(plant, level).map((b) => ({ id: b.id, label: b.name }))]}
          covered={view.data ? PANEL : 0} selection={selection} onSelect={select} onActivate={(id, byKey) => { if (selection.length === 1 && selection[0] === id) { keyed.current = !!byKey; select([id]); } }} onEnter={onEnter} onLeave={onLeave} onUndo={undo} onRedo={redo} onDelete={onPlant ? drop : undefined} onDropItem={onPlant ? add : undefined} onRejected={setNotice}
          onMove={!onPlant ? undefined : (positions) => edit((p) => move(p, Object.fromEntries(Object.entries(positions).map(([id, xy]) => [isTerminal(id) ? `${id.slice(1)}@${level}` : id, xy]))), `move:${Object.keys(positions).sort().join()}`)}
          connectionProblem={(from, to) => { try { join(plant, from, to); return null; } catch (e) { return (e as { reason?: string }).reason ?? (e as Error).message; } }}
          onConnect={!onPlant ? undefined : (from, to) => { let id = ''; setNotice(edit((p) => { const made = join(p, from, to); id = made.id; return made.plant; })); if (id) select([id], false); }}
          empty={level !== null ? undefined : <div className={styles.start}><strong>Draw the plant</strong><p>Add the raw material, then the stages in order. Each one connects to the one before it.</p></div>} />
        {level !== null && empty && onPlant && <p className={styles.startInside}>{inside === 'operation' ? 'Add the operations of this stage.' : 'Add the equipment of this operation.'}</p>}
        {notice && <p className={styles.toast} role="alert"><span>{notice.text}</span>{notice.undo && <button type="button" className={styles.link} onClick={() => { notice.undo!(); setNotice(null); }}>Undo</button>}<button className={styles.icon} aria-label="Close" onClick={() => setNotice(null)}>×</button></p>}
      </div>
      {readModel && read && <ModelReader key={read.id} name={read.name} model={readModel} onClose={() => setReading(null)} />}
      {drawer && <section id="plant-tray" tabIndex={-1} className={styles.tray} data-tray={drawer} aria-label={trays.find((t) => t.id === drawer)!.label}>
        {drawer === 'add' && (box ?? <PlantPalette key={level} level={inside} parent={parent} onAdd={add} />)}{drawer === 'sheets' && pile}
        {tray === 'materials' && <CheckProblem engine={engine} />}{tray === 'materials' && <MaterialTable plant={plant} level={level} engine={engine} selected={chosen} />}
        {tray === 'missing' && <><CheckProblem engine={engine} /><Failure engine={engine} plant={plant} onShow={onShow} /><Proposals plant={plant} edit={edit} engine={engine} /></>}
        {tray === 'missing' && (listed.length ? <ul className={styles.missing}>{listed.map((f) => <li key={f.id}><button type="button" onClick={() => show(f)}><System state={f.severity === 'wrong' ? 'wrong' : f.severity === 'missing' ? 'todo' : 'idle'}>{SEVERITY[f.severity]}</System><strong>{f.subject}</strong><span>{f.message}</span><small>{place(f)}</small></button></li>)}</ul> : <System state={whole.state} block>{whole.state === 'ok' ? 'The plant is complete.' : whole.text === 'Waits for Setup' ? 'Nothing is missing in the drawing. Setup still needs data.' : whole.text}</System>)}
      </section>}
        {view.data && <aside id="plant-data" tabIndex={-1} className={styles.properties} aria-label="Data"><button type="button" className={styles.close} onClick={closeData}>Close data</button>
          <PlantProperties plant={plant} edit={edit} engine={engine} level={level} selected={chosen} count={selection.length} notices={<Notices findings={findings.filter((f) => f.select !== null && f.select === (chosen ?? level) && f.severity !== 'unavailable' && !(f.id.startsWith('engine:') && f.message.startsWith('Choose the published unit')))} />} onEnter={onEnter} onDeleted={() => (chosen && chosen !== level ? select([]) : onLeave(parent?.parent ?? null))} /></aside>}
      </div>
      {piled && <aside className={styles.rack} aria-label="Sheets">{pile}</aside>}
      <footer className={styles.foot}>
        <div role="group" aria-label="Drawers">{trays.map((t) => <button key={t.id} id={`plant-${t.id}-toggle`} type="button" aria-expanded={isOpen(t.id)} onClick={() => (wide && t.id === 'add' ? setTools(!tools) : wide && t.id === 'sheets' ? (setBeside(!piled), view.data && setView({ ...view, data: false })) : toggle(isOpen(t.id) ? null : t.id))}>{t.label}{!!t.count && <em>{t.count}</em>}</button>)}</div>
        <RunState engine={engine} /><RunButton engine={engine} className={styles.next} otherwise={{ label: 'Next: Results', onClick: onNext }} />
      </footer>
    </div>
  );
}
