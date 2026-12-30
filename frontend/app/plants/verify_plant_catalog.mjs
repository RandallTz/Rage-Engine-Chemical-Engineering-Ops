// The published catalog reaches the plant screen in English: every substance, package, datum and source has its text.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { load } from '../../modules/load-module.mjs';
const T = load('app/plants/catalogText');
// Kept equal to the service by tests/generar_ejemplos_motor_catalogo.py and its verifier.
const catalog = JSON.parse(fs.readFileSync('../docs/ejemplos/motor-catalogo/motor-catalogo.json', 'utf8'));
const SPANISH = /[áéíóúñ¿¡]|\b\d+a ed\b|\bap[eé]ndice\b| a \d|\b(agua|hielo|mezcla|l[ií]quido|vapor ideal|soluci[oó]n|par[aá]metros|acetato|ajuste|datos?|fuente|libro|seg[uú]n|de|del|la|los|las|con|para|por|y)\b/i;
const english = (text, about) => assert.ok(!SPANISH.test(text), `${about}: "${text}"`);
let texts = 0;
for (const s of catalog.sustancias) {
  const name = T.substanceName(s.cas); assert.ok(!name.startsWith('CAS '), `${s.cas} (${s.nombre}) has no English name`); english(name, s.cas); texts++;
  for (const p of s.datosPuros.propiedades ?? []) { english(T.sourceText(p.fuente), `${s.cas} ${p.id}`); texts++; }
}
for (const p of catalog.paquetes) {
  assert.notEqual(T.packageName(p.modelo.id), p.modelo.id, `${p.modelo.id} has no English name`); english(T.packageName(p.modelo.id), p.modelo.id); texts++;
  for (const key of p.requisitos.porEspecie) { const name = T.dataName(key); assert.notEqual(name, 'another datum', key); english(name, key); texts++; }
}
assert.equal(T.sourceText('Poling, 5a ed., apendice A'), 'Poling, 5th ed., appendix A'); assert.equal(T.sourceText('Perry, 1a ed.; fit a 298.15 K'), 'Perry, 1st ed.; fit at 298.15 K'); assert.equal(T.sourceText('Wagner 22 (1983) 313'), 'Wagner 22 (1983) 313');
assert.equal(T.substanceName('110-54-3'), 'CAS 110-54-3'); for (const id of ['constructor', 'toString']) assert.equal(T.packageName(id), id);
// The screen reads no published name directly, and says whose limits the package table shows.
const screen = fs.readFileSync('app/plants/SubstancesPhase.tsx', 'utf8');
for (const [, field] of screen.matchAll(/(?<!\$)\{[a-z]+\.(nombre|fuente|motivo|condicion|forma)\}/g)) assert.fail(`${field} is shown as published`);
assert.match(screen, /They are not the range of your mixture/); assert.equal(screen.match(/<span>Package limits<\/span>/g)?.length, 1, 'the limits of each package say whose they are');
console.log(`plant catalog: ${texts} texts in English`);
