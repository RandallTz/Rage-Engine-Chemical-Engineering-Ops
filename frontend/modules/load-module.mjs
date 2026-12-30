// Loads a TypeScript file and what it imports, for the checks that run in Node. Styles become an empty object.
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import ts from 'typescript';

const require = createRequire(import.meta.url), cache = new Map();
export function load(file) {
  file = path.resolve(file);
  if (!/\.(tsx?|css|json)$/.test(file)) file = [`${file}.ts`, `${file}.tsx`, path.join(file, 'index.ts'), path.join(file, 'index.tsx')].find((f) => fs.existsSync(f)) ?? file;
  if (file.endsWith('.css')) return { default: new Proxy({}, { get: (_, key) => String(key) }), __esModule: true };
  if (file.endsWith('.json')) return JSON.parse(fs.readFileSync(file, 'utf8'));
  if (cache.has(file)) return cache.get(file).exports;
  const loaded = { exports: {} }; cache.set(file, loaded);
  const code = ts.transpileModule(fs.readFileSync(file, 'utf8'), { fileName: file, compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true } }).outputText;
  new Function('module', 'exports', 'require', code)(loaded, loaded.exports, (id) => (id.startsWith('.') ? load(path.resolve(path.dirname(file), id)) : id.endsWith('.css') ? {} : require(id)));
  return loaded.exports;
}
