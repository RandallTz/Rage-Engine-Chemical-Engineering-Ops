// Every reusable module stands alone: README, typed entry, own check, and no import from outside frontend/modules.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const root = path.dirname(fileURLToPath(import.meta.url));
/** Packages a module may use. Adding one is a decision: check its licence and name it in the module's README. */
const PACKAGES = ['react', 'react-dom', '@xyflow/react', 'three'];
export function problems(file, source) {
  const found = [];
  const check = (id) => {
    if (id.startsWith('.')) { const target = path.relative(root, path.resolve(path.dirname(file), id)); if (target.startsWith('..') || path.isAbsolute(target)) found.push(`${path.relative(root, file)} imports ${id}, outside modules/`); }
    else if (!PACKAGES.some((p) => id === p || id.startsWith(`${p}/`))) found.push(`${path.relative(root, file)} imports the package ${id}`);
  };
  const visit = (node) => {
    if ((ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) && node.moduleSpecifier) check(node.moduleSpecifier.text);
    else if (ts.isImportTypeNode(node)) check(node.argument.literal.text);
    else if (ts.isExternalModuleReference(node)) check(node.expression.text);
    else if (ts.isCallExpression(node) && (node.expression.kind === ts.SyntaxKind.ImportKeyword || node.expression.getText?.(tree) === 'require')) { const a = node.arguments[0]; if (a && ts.isStringLiteralLike(a)) check(a.text); else found.push(`${path.relative(root, file)} has an import that cannot be checked`); }
    ts.forEachChild(node, visit);
  };
  const tree = ts.createSourceFile(file, source, ts.ScriptTarget.Latest, true, file.endsWith('x') ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
  visit(tree);
  return found;
}
const walk = (dir) => fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => (e.isDirectory() ? walk(path.join(dir, e.name)) : [path.join(dir, e.name)]));
const names = fs.readdirSync(root, { withFileTypes: true }).filter((e) => e.isDirectory()).map((e) => e.name);
assert.ok(names.length >= 4);
let files = 0;
for (const name of names) {
  const dir = path.join(root, name);
  assert.ok(fs.existsSync(path.join(dir, 'README.md')), `${name} has no README.md`);
  assert.ok(fs.existsSync(path.join(dir, 'index.ts')) || fs.existsSync(path.join(dir, 'index.tsx')), `${name} has no typed entry`);
  assert.ok(fs.existsSync(path.join(dir, `verify_${name.replaceAll('-', '_')}.mjs`)), `${name} has no check of its own`);
  for (const file of walk(dir)) {
    if (/\.tsx?$/.test(file)) { files++; assert.deepEqual(problems(file, fs.readFileSync(file, 'utf8')), []); }
    if (file.endsWith('.css')) { files++; assert.ok(!/@import|url\(/.test(fs.readFileSync(file, 'utf8')), `${name}: a style loads another file`); }
  }
}
// The rule itself detects each way of reaching outside.
const sample = path.join(root, 'sample', 'index.tsx');
for (const bad of ["import x from '../../app/plants/plantStore';", "export * from '../../motores/modelo/flowsheet';", "const a = import('../../app/x');", "const b = require('../../../core');", "type T = import('../../motores/modelo/contrato').ModeloComun;", "import '@/app/globals.css';", "import x from 'next/link';", 'const c = import(name);'])
  assert.equal(problems(sample, bad).length, 1, bad);
assert.deepEqual(problems(sample, "import { useState } from 'react'; import { record } from '../edit-history';"), []);
console.log(`modules: ${names.length} modules and ${files} files import nothing from outside frontend/modules`);
