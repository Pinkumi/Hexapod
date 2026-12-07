/* Cada selector #id usado por los scripts del panel existe en index.html (sin navegador). */
const fs = require('node:fs'), assert = require('node:assert/strict');
const html = fs.readFileSync('frontend/index.html', 'utf8');
const ids = new Set([...html.matchAll(/\sid="([^"]+)"/g)].map(m => m[1]));
const dynamic = new Set(['stc_', 'mount', 'mountPhi', 'mountOk']);  // creados por JS
const missing = [];
for (const file of fs.readdirSync('frontend/js')) {
  const source = fs.readFileSync('frontend/js/' + file, 'utf8');
  for (const m of source.matchAll(/\$\('#([A-Za-z0-9_-]+)'\)/g)) {
    if (!ids.has(m[1]) && ![...dynamic].some(p => m[1].startsWith(p))) missing.push(`${file}: #${m[1]}`);
  }
}
const duplicates = [...html.matchAll(/\sid="([^"]+)"/g)].map(m => m[1]).filter((id, i, all) => all.indexOf(id) !== i);
assert.deepEqual(missing, [], 'IDs inexistentes: ' + missing.join(', '));
assert.deepEqual(duplicates, [], 'IDs duplicados: ' + duplicates.join(', '));
console.log(`Panel: ${ids.size} ids, todos los selectores de los scripts existen y no hay duplicados.`);
