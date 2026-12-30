// Every unit offered by the plant forms has an accepted dimension in the project's single units service (core/unidades).
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import path from 'node:path';
import { load } from '../../modules/load-module.mjs';
const { QUANTITIES } = load('app/plants/document/kinds');
const code = `import json,sys
from core import unidades as un
names=set(un.MAGNITUDES); out={}
for u in json.load(sys.stdin):
    i=un.interpretar(u); out[u]={"names":list(un.magnitudes_de(i["dimension"])),"offset":float(i["desplazamiento"])}
print(json.dumps({"names":sorted(names),"units":out}))`;
const units = [...new Set(Object.values(QUANTITIES).flatMap((q) => q.suggested))];
const run = spawnSync(process.env.PYTHON ?? 'python', ['-c', code], { cwd: path.resolve('..'), input: JSON.stringify(units), encoding: 'utf8', env: { ...process.env, PYTHONUTF8: '1' } });
assert.equal(run.status, 0, run.stderr);
const service = JSON.parse(run.stdout);
for (const [id, q] of Object.entries(QUANTITIES)) {
  for (const m of q.magnitudes) assert.ok(service.names.includes(m), `${id}: the service has no quantity ${m}`);
  for (const u of q.suggested) {
    assert.ok(service.units[u].names.some((m) => q.magnitudes.includes(m)), `${id}: ${u} is ${service.units[u].names}`);
    // The reader rejects negative amounts, pressures and sizes by the written number, which needs scales without offset.
    if (id !== 'temperature') assert.equal(service.units[u].offset, 0, `${id}: ${u} has an offset`);
  }
}
console.log(`plant units: ${units.length} units agree with the units service`);
