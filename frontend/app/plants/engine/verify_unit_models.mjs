// The mathematics that the screen shows of each published unit: every equation that the Engine gives is somewhere in the reader.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { load } from '../../../modules/load-module.mjs';
const { developmentOf, FAMILIES, readUnitModel } = load('app/plants/engine/model'), root = path.resolve('../published-templates');
const units = fs.readdirSync(root, { withFileTypes: true }).filter((d) => d.isDirectory()).map((d) => d.name).flatMap((id) => fs.readdirSync(path.join(root, id)).map((version) => path.join(root, id, version, 'template.json'))).filter((f) => fs.existsSync(f)).map((f) => JSON.parse(fs.readFileSync(f, 'utf8')));
assert.ok(units.length >= 9);
const code = 'import json,sys\nfrom core.modelo import leer_modelo_comun\nfrom core.modelo.equation_workbench import describe_for_authoring\nprint(json.dumps([describe_for_authoring(leer_modelo_comun(m)) for m in json.load(sys.stdin)]))';
const run = spawnSync(process.env.PYTHON ?? 'python', ['-c', code], { cwd: path.resolve('..'), input: JSON.stringify(units.map((u) => u.model)), encoding: 'utf8', maxBuffer: 2 ** 28, env: { ...process.env, PYTHONUTF8: '1' } });
assert.equal(run.status, 0, run.stderr); const reports = JSON.parse(run.stdout), read = {}; let count = 0;
units.forEach((unit, i) => {
  const model = readUnitModel(unit, reports[i]), current = new Set(), before = new Set(); read[unit.id] = model;
  for (const f of FAMILIES) for (const v of model.volumes) { const d = developmentOf(model, f.id, v.id); for (const r of [...d.result, ...d.shared]) { assert.ok(r.current, r.id); current.add(r.id); } for (const r of [...d.roots, ...d.steps]) before.add(r.id); }
  const missing = (rows, shown) => rows.filter((r) => !shown.has(r.id)).map((r) => `${unit.id}: ${r.family} of ${r.ownerId}, ${r.latex}`);
  assert.deepEqual(missing(model.report.equations.filter((r) => r.current), current), [], 'a current equation is left out'); assert.deepEqual(missing(model.report.equations, new Set([...current, ...before])), [], 'a step is left out'); count += model.report.equations.length;
});
// Relations that belong to no region, by name.
const shared = (id, family, ...words) => { const m = read[id], rows = developmentOf(m, family, m.volumes[0].id).shared; assert.ok(rows.some((r) => words.every((w) => r.latex.includes(w))), `${id}: ${words.join(' ')}`); };
shared('splitter-ethanol-water-process', 'matter', 'secondTargetFlow', 'splitFraction', 'liquidMassFlow'); shared('splitter-ethanol-water-process', 'momentum', 'p_{2}', 'secondOutletPressure'); shared('two-phase-drum-ethanol-water', 'matter', 'vapourMolarOutflow', 'withdrawalCoefficient');
console.log(`unit models: ${count} equations of ${units.length} units, none left out`);
