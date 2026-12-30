'use client';
import { useState } from 'react';
import type { CatalogoMotor, PropiedadPura } from '../motor/contratoCatalogo';
import type { Plant } from './document/contract';
import { addSubstance, removeSubstance, setPackage } from './document/edit';
import { dataName, packageName, sourceText, substanceName } from './catalogText';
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

export default function SubstancesPhase({ plant, edit, engine }: { plant: Plant; edit: EditPlant; engine: EngineCatalog }) {
  const { catalog, status, retry } = engine;
  const [filter, setFilter] = useState(''), [shown, setShown] = useState<string | null>(null), [material, setMaterial] = useState(''), [error, setError] = useState<string | null>(null);
  const chosen = new Map(plant.substances.filter((s) => s.cas).map((s) => [s.cas!, s.id]));
  const toggle = (cas: string, name: string) => setError(edit((p) => (chosen.has(cas) ? removeSubstance(p, chosen.get(cas)!) : addSubstance(p, name, cas))));
  const words = filter.trim().toLowerCase();
  const rows = catalog?.sustancias.filter((s) => `${substanceName(s.cas)} ${s.nombre} ${s.cas}`.toLowerCase().includes(words)) ?? [];
  const detail = catalog?.sustancias.find((s) => s.cas === (shown ?? plant.substances.find((x) => x.cas)?.cas));
  const packagesOf = (c: CatalogoMotor, cas: string) => c.paquetes.filter((p) => p.especies.some((e) => e.cas === cas && e.admitida)).length;
  return (
    <div className={styles.substances}>
      <div className={styles.catalog}>
        <header className={styles.paneHead}><h2>Substances in the Engine</h2>{catalog && <input type="search" aria-label="Find a substance" placeholder="Find by name or CAS" value={filter} onChange={(e) => setFilter(e.target.value)} />}</header>
        {status === 'offline' && <div className={styles.offline} role="alert"><p><strong>The calculation service does not answer.</strong> {catalog ? 'This list is the last one received.' : 'The list of substances cannot be shown. The substances already chosen are kept.'}</p><button className={styles.button} onClick={retry}>Try again</button></div>}
        {status === 'loading' && !catalog && <p className={styles.quiet} role="status">Reading the catalog of the Engine.</p>}
        {catalog && <div className={styles.scroll}><table className={`${styles.table} ${styles.stack}`}>
          <thead><tr><th><span className={styles.hidden}>Chosen</span></th><th>Substance</th><th>CAS</th><th>Molar mass (kg/mol)</th><th>Liquid data</th><th>Packages</th></tr></thead>
          <tbody>{rows.map((s) => { const name = substanceName(s.cas); return (
            <tr key={s.cas} data-on={detail?.cas === s.cas}>
              <td><input type="checkbox" checked={chosen.has(s.cas)} onChange={() => { toggle(s.cas, name); setShown(s.cas); }} aria-label={`Use ${name}`} /></td>
              <td><button className={styles.rowButton} onClick={() => setShown(s.cas)}>{name}</button></td><td data-label="CAS" className={styles.number}>{s.cas}</td><td data-label="Molar mass (kg/mol)" className={styles.number}>{s.masaMolar.valor}</td>
              <td data-label="Liquid data" className={styles.number}>{range(s.datosPuros.dominioLiquido)}</td><td data-label="Packages" className={styles.number}>{packagesOf(catalog, s.cas)} of {catalog.paquetes.length}</td>
            </tr>); })}</tbody></table>
          {!rows.length && <p className={styles.quiet}>No substance matches “{filter}”.</p>}
          <h2 className={styles.subhead} id="package-title">Property package</h2>
          <p className={styles.quiet}>The way the Engine calculates the properties of these substances. The limits below are those of the whole package, over every substance it admits. <strong>They are not the range of your mixture</strong>, which can be narrower.</p>
          <table className={`${styles.table} ${styles.stack}`} aria-labelledby="package-title">
            <thead><tr><th><span className={styles.hidden}>Chosen</span></th><th>Package</th><th>Admits your substances</th><th>Package limits, temperature</th><th>Package limits, pressure (Pa)</th></tr></thead>
            <tbody>{catalog.paquetes.map((p) => {
              const on = plant.propertyPackage?.id === p.modelo.id && plant.propertyPackage.version === p.modelo.version, mine = plant.substances.filter((s) => s.cas);
              const out = mine.filter((s) => !p.especies.some((e) => e.cas === s.cas && e.admitida)), extra = p.requisitos.porPar.length || p.requisitos.porGrupo.length;
              return (<tr key={`${p.modelo.id}:${p.modelo.version}`} data-on={on}>
                <td><input type="radio" name="package" checked={on} onChange={() => setError(edit((x) => setPackage(x, { id: p.modelo.id, version: p.modelo.version })))} aria-label={`Use ${packageName(p.modelo.id)}`} /></td>
                <td>{packageName(p.modelo.id)}</td>
                <td data-label="Admits your substances">{!mine.length ? '–' : out.length ? <span className={styles.warn}>Not {out.map((s) => s.name).join(', ')}</span> : extra ? 'Yes; the interaction data are checked when calculating' : 'Yes'}</td>
                <td data-label="Package limits, temperature" className={styles.number}>{range(p.dominio)}</td><td data-label="Package limits, pressure (Pa)" className={styles.number}>{p.dominio ? `${p.dominio.P[0].toLocaleString('en')} to ${p.dominio.P[1].toLocaleString('en')}` : '–'}</td></tr>);
            })}</tbody></table></div>}
      </div>
      <aside className={styles.chosen} aria-label="Substances of this plant">
        <header className={styles.paneHead}><h2>In this plant</h2><span className={styles.quietInline}>{plant.substances.length}</span></header>
        <div className={styles.scroll}>
          {!plant.substances.length && <p className={styles.quiet}>Mark the substances of your process in the list. They are the ones you can use in the raw materials.</p>}
          <ul className={styles.chosenList}>{plant.substances.map((s) => <li key={s.id}><button className={styles.rowButton} disabled={!s.cas} onClick={() => setShown(s.cas)}>{s.name}</button><span>{s.cas ?? 'No property data'}</span><button className={styles.icon} aria-label={`Remove ${s.name}`} title="Remove" onClick={() => setError(edit((p) => removeSubstance(p, s.id)))}>×</button></li>)}</ul>
          <form className={styles.inlineForm} onSubmit={(e) => { e.preventDefault(); if (!material.trim()) return; const problem = edit((p) => addSubstance(p, material.trim(), null)); setError(problem); if (!problem) setMaterial(''); }}>
            <label htmlFor="other-material">Material that is not in the list, for example starch</label>
            <div><input id="other-material" value={material} maxLength={80} autoComplete="off" onChange={(e) => setMaterial(e.target.value)} /><button className={styles.button} disabled={!material.trim()}>Add</button></div>
            <small>The Engine has no data for it. Only stages marked as assumed can treat it.</small>
          </form>
          {error && <p className={styles.fieldError} role="alert">{error}</p>}
          {plant.propertyPackage && !catalog && <p className={styles.quiet}>Property package: {packageName(plant.propertyPackage.id)}</p>}
          {detail && <section className={styles.detail} aria-label={`Data of ${substanceName(detail.cas)}`}><h3>{substanceName(detail.cas)}</h3>
            {detail.datosPuros.propiedades?.map((p) => <PropertyRow key={p.id} p={p} />)}
            {detail.datosPuros.estado === 'incompletos' && <p className={styles.warn}>Some of its data are missing: {detail.datosPuros.faltantes.map((f) => dataName(f.dato)).join(', ')}.</p>}</section>}
        </div>
      </aside>
    </div>
  );
}
