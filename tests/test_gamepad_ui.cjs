/* Control PlayStation falso: verifica el mapeo sin navegador ni robot. */
const assert = require('node:assert/strict'), vm = require('node:vm'), fs = require('node:fs');
class Element {
  constructor(id) { this.id = id; this.dataset = {}; this.value = '15'; this.hidden = false; this.checked = false; this.textContent = ''; this.events = {};
    this.classList = {add() {}, remove() {}, toggle() {}}; }
  addEventListener(t, f) { this.events[t] = f; }
  setPointerCapture() {}
  querySelector() { return new Element('x'); }
}
const elements = new Map();
const $ = id => { if (!elements.has(id)) elements.set(id, new Element(id)); return elements.get(id); };
let now = 0; const timers = [];
const schedule = (fn, ms, repeat) => { const t = {fn, due: now + ms, ms, repeat, alive: true}; timers.push(t); return t; };
function advance(ms) {
  const end = now + ms;
  for (;;) {
    const t = timers.filter(t => t.alive && t.due <= end).sort((a, b) => a.due - b.due)[0];
    if (!t) break;
    now = t.due; if (t.repeat) t.due += t.ms; else t.alive = false; t.fn();
  }
  now = end;
}
const button = () => ({pressed: false, value: 0});
const pad = {connected: true, index: 0, id: 'Generic PlayStation-style controller', mapping: 'standard', axes: [0, 0, 0, 0],
  buttons: Array.from({length: 17}, button)};
const calls = [], fetches = [];
const ctx = {
  $, console, Math, Object, String, Set, JSON, Promise,
  setText: (el, t) => { el.textContent = t; }, showError() {}, dismissError() {},
  action: async task => { try { return await task(); } catch (e) {} }, refresh: async () => {},
  request: async (url, body) => { calls.push({url, body}); return {state: 'INACTIVO', token: 'token'}; },
  fetch: async (url) => { fetches.push(url); return {json: async () => ({})}; },
  latestVision: null, navigator: {getGamepads: () => [pad]},
  document: {hidden: false, activeElement: null, addEventListener() {}, querySelectorAll: () => []},
  window: {controlToken: 'token', isSecureContext: true, addEventListener() {}},
  setTimeout: (fn, ms) => schedule(fn, ms, false), clearTimeout: t => { if (t) t.alive = false; },
  setInterval: (fn, ms) => schedule(fn, ms, true),
};
vm.createContext(ctx);
for (const f of ['frontend/js/motion.js', 'frontend/js/gamepad.js']) vm.runInContext(fs.readFileSync(f, 'utf8'), ctx);
vm.runInContext('window.renderMotion = () => {}; window.controlToken = "token"', ctx);
const flush = () => new Promise(r => setImmediate(r));
const press = (i, v = true) => { pad.buttons[i] = {pressed: v, value: v ? 1 : 0}; };
(async () => {
  // Apagado: el stick no mueve, pero ○ y L2+R2 sí actúan.
  pad.axes = [0, -1]; advance(600); await flush();
  assert.equal(calls.filter(c => c.url === '/api/motion/step').length, 0);
  assert.match($('#padStatus').textContent, /Detectado/);
  press(1); advance(60); press(1, false); advance(60); await flush();
  assert.equal(fetches.at(-1), '/api/motion/stop');
  press(6); press(7); advance(60); await flush();
  assert.equal(fetches.at(-1), '/api/motion/emergency');
  press(6, false); press(7, false); pad.axes = [0, 0]; advance(60);
  // Activado: toque corto del stick = un paso; mantener = latidos y luego release.
  $('#padEnabled').checked = true;
  pad.axes = [0, -1]; advance(100); pad.axes = [0, 0]; advance(100); await flush();
  let steps = calls.filter(c => c.url === '/api/motion/step');
  assert.equal(JSON.stringify(steps.at(-1).body), JSON.stringify({direction: 'adelante', hold: false}));
  calls.length = 0;
  pad.axes = [.8, .8]; advance(450); await flush();             // diagonal atrás-derecha, mantenido
  for (let i = 0; i < 4; i++) { advance(150); await flush(); }
  steps = calls.filter(c => c.url === '/api/motion/step' && c.body.hold);
  assert.ok(steps.length >= 3 && steps.every(c => c.body.direction === 'atras_derecha'));
  pad.axes = [-1, 0]; advance(100); await flush();               // cambiar sin pasar por el centro: se ignora
  assert.ok(calls.filter(c => c.url === '/api/motion/step').every(c => c.body.direction === 'atras_derecha'));
  pad.axes = [0, 0]; advance(100); await flush();
  assert.equal(calls.at(-1).url, '/api/motion/release');
  press(3); advance(60); press(3, false); advance(60); await flush();
  assert.equal(JSON.stringify(calls.at(-1).body), JSON.stringify({name: 'levantarse', params: {}}));
  press(4); advance(60); press(4, false); advance(60); await flush();
  assert.equal(JSON.stringify(calls.at(-1).body), JSON.stringify({name: 'girar', params: {degrees: 15}}));
  // Página no segura (http://pinkupi.local): no se lee el control y se explica cómo abrirla.
  vm.runInContext('window.isSecureContext = false', ctx);
  advance(60);
  assert.match($('#padStatus').textContent, /localhost/);
  console.log('Control PlayStation: STOP, EMERGENCIA, toque, mantener, cambio de dirección, botones y contexto seguro correctos.');
})().catch(e => { console.error(e); process.exitCode = 1; });
