'use client';
import { useState } from 'react';
import type { CatalogoMotor, PropiedadPura } from '../motor/contratoCatalogo';
import type { Plant } from './document/contract';
import { addSubstance, removeSubstance, setPackage } from './document/edit';
import { dataName, packageName, sourceText, substanceName } from './catalogText';
import { toneOf, uncoloured } from './matter';
import type { EngineCatalog } from './useEngine';
import type { EditPlant } from './usePlantDocument';
import styles from './plants.module.css';

const range = (d: { T: [number, number] } | undefined) => (d ? `${d.T[0]} to ${Number(d.T[1].toFixed(2))} K` : '–');
const PROPERTY = { presion_vapor: 'Vapour pressure', cp_gas_ideal: 'Ideal-gas heat capacity', volumen_liquido: 'Liquid molar volume' } as const;
function PropertyRow({ p }: { p: PropiedadPura }) {
  const c = p.id === 'volumen_liquido' ? null : p.coeficientes;
  return <div className={styles.property}><h4>{PROPERTY[p.id]}</h4><p>{p.id === 'volumen_liquido' ? `${p.valor.toPrecision(6)} ${p.unidad}` : `${range(p.dominio)}, result in ${p.unidad}`}</p>
    {c && <dl>{Object.entries(c).map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>}<small>Source: {sourceText(p.fuente)}</small></div>;
}
type Page = 'choose' | 'package';

export default function SubstancesPhase({ plant, edit, engine, onNext }: { plant: Plant; edit: EditPlant; engine: EngineCatalog; onNext: () => void }) {
  const { catalog, status, retry } = engine;
  const [page, setPage] = useState<Page>('choose'), [filter, setFilter] = useState(''), [shown, setShown] = useState<string | null>(null), [material, setMaterial] = useState(''), [error, setError] = useState<string | null>(null);
  const chosen = new Map(plant.substances.filter((s) => s.cas).map((s) => [s.cas!, s.id])), words = filter.trim().toLowerCase(), listed = catalog?.sustancias ?? [];
  const tiles = listed.filter((s) => `${substanceName(s.cas)} ${s.cas}`.toLowerCase().includes(words)), own = plant.substances.filter((s) => !listed.some((x) => x.cas === s.cas));
  const toggle = (cas: string) => setError(edit((p) => (chosen.has(cas) ? removeSubstance(p, chosen.get(cas)!) : addSubstance(p, substanceName(cas), cas))));
  const detail = listed.find((s) => s.cas === shown), close = () => { setShown(null); if (shown) document.getElementById(`data-${shown}`)?.focus(); };
  const mine = plant.substances.filter((s) => s.cas), refused = (p: CatalogoMotor['paquetes'][number]) => mine.filter((s) => !p.especies.some((e) => e.cas === s.cas && e.admitida));
  const packages = [...(catalog?.paquetes ?? [])].sort((a, b) => refused(a).length - refused(b).length), pkg = plant.propertyPackage;
  return (
    <div className={styles.design} onKeyDown={(e) => { if (e.key === 'Escape' && shown) close(); }}>
      <header className={styles.sheetHead}>
        <h2>Substances</h2><p>{page === 'choose' ? 'Choose everything that goes through the plant. Each one has the same colour in every sheet.' : 'How the Engine calculates the properties of these substances.'}</p>
      </header>
      <div className={styles.canvas}>
        <div className={styles.page}>
          {status === 'offline' && <div className={styles.offline} role="alert"><p><strong>The calculation service does not answer.</strong> {catalog ? 'This list is the last one received.' : 'The list of substances cannot be shown. The substances already chosen are kept.'}</p><button className={styles.button} onClick={retry}>Try again</button></div>}
          {status === 'loading' && !catalog && <p className={styles.quiet} role="status">Reading the catalog of the Engine.</p>}
          {error && <p className={styles.fieldError} role="alert">{error}</p>}
          {page === 'choose' ? <>
            {listed.length > 16 && <input className={styles.search} type="search" aria-label="Find a substance" placeholder="Find by name or CAS" value={filter} onChange={(e) => setFilter(e.target.value)} />}
            <ul className={styles.tiles} aria-label="Substances">
              {tiles.map((s) => { const name = substanceName(s.cas), id = chosen.get(s.cas); return (
                <li key={s.cas} data-on={!!id} {...(id ? toneOf(plant.substances, id) : {})}>
                  <label><input type="checkbox" checked={!!id} onChange={() => toggle(s.cas)} aria-label={`Use ${name}`} /><strong>{name}</strong><span>{s.cas}</span><span>{s.masaMolar.valor} kg/mol</span></label>
                  <button type="button" id={`data-${s.cas}`} aria-label={`Data of ${name}`} aria-expanded={shown === s.cas} onClick={() => setShown(shown === s.cas ? null : s.cas)}>Data</button></li>); })}
              {own.map((s) => <li key={s.id} data-on="true" {...toneOf(plant.substances, s.id)}><div><strong>{s.name}</strong><span>{s.cas ?? 'No property data'}</span></div><button type="button" aria-label={`Remove ${s.name}`} onClick={() => setError(edit((p) => removeSubstance(p, s.id)))}>Remove</button></li>)}
              <li className={styles.otherTile}><form onSubmit={(e) => { e.preventDefault(); if (!material.trim()) return; const problem = edit((p) => addSubstance(p, material.trim(), null)); setError(problem); if (!problem) setMaterial(''); }}>
                <label htmlFor="other-material">Another material, for example starch</label>
                <input id="other-material" value={material} maxLength={80} autoComplete="off" placeholder="Name" onChange={(e) => setMaterial(e.target.value)} /><button className={styles.button} disabled={!material.trim()}>Add</button>
                <small>Without property data. Only stages marked as assumed can treat it.</small></form></li>
            </ul>
            {uncoloured(plant.substances) && <p className={styles.quiet}>There are more substances than colours. Those with a white mark are told apart by their name.</p>}
            {!tiles.length && words && <p className={styles.quiet}>No substance matches “{filter}”.</p>}
          </> : <>
            <ul className={styles.packages} aria-label="Property packages">{packages.map((p) => {
              const on = pkg?.id === p.modelo.id && pkg.version === p.modelo.version, out = refused(p), extra = plant.substances.some((s) => !s.cas), name = packageName(p.modelo.id);
              return <li key={`${p.modelo.id}:${p.modelo.version}`} data-on={on} data-refused={out.length > 0}>
                <label><input type="radio" name="package" checked={on} onChange={() => setError(edit((x) => setPackage(x, { id: p.modelo.id, version: p.modelo.version })))} aria-label={`Use ${name}`} /><strong>{name}</strong></label>
                <p>{!mine.length ? 'Choose the substances first' : out.length ? `Does not admit ${out.map((s) => s.name).join(', ')}` : `Admits your substances${extra ? ' that have data; the interaction data are checked when calculating' : ''}`}</p>
                <p className={styles.number}><span>Package limits</span> {range(p.dominio)}{p.dominio && <><br />{p.dominio.P[0].toLocaleString('en')} to {p.dominio.P[1].toLocaleString('en')} Pa</>}</p></li>; })}</ul>
            {!catalog && pkg && <p className={styles.quiet}>Property package: {packageName(pkg.id)}</p>}
            {catalog && <p className={styles.quiet}>The limits are those of the whole package, over every substance it admits. <strong>They are not the range of your mixture</strong>, which can be narrower.</p>}
          </>}
        </div>
        {detail && <aside className={styles.properties} aria-label={`Data of ${substanceName(detail.cas)}`}><button type="button" className={styles.close} autoFocus onClick={close}>Close data</button>
          <div className={styles.propertiesHead}><h2>{substanceName(detail.cas)}</h2><p>{detail.cas}</p></div>
          {detail.datosPuros.propiedades?.map((p) => <PropertyRow key={p.id} p={p} />)}
          {detail.datosPuros.estado === 'incompletos' && <p className={styles.quiet}>Some of its data are missing: {detail.datosPuros.faltantes.map((f) => dataName(f.dato)).join(', ')}.</p>}</aside>}
      </div>
      <footer className={styles.foot}>
        <div role="group" aria-label="Pages"><button type="button" aria-pressed={page === 'choose'} onClick={() => setPage('choose')}>Choose{plant.substances.length > 0 && <em>{plant.substances.length}</em>}</button><button type="button" aria-pressed={page === 'package'} onClick={() => { setPage('package'); setShown(null); }}>Property package{!pkg && <em>1</em>}</button></div>
        {page === 'choose' ? <button type="button" className={styles.next} onClick={() => { setPage('package'); setShown(null); }}>Next: Property package</button> : <button type="button" className={styles.next} onClick={onNext}>Next: Plant</button>}
      </footer>
    </div>
  );
}
