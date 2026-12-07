/* DOM mínimo, temporizadores y fetch falsos: verifica toque, mantener, soltar y STOP. Nunca contacta al robot. */
const assert = require('node:assert/strict'), vm = require('node:vm'), fs = require('node:fs');
const listeners = new Map();
class Element {
  constructor(id) { this.id = id; this.dataset = {}; this.value = '50'; this.hidden = false; this.textContent = ''; this.events = {}; this.classList = {set: new Set(), add: c => this.classList.set.add(c), remove: c => this.classList.set.delete(c), toggle: (c, v) => v ? this.classList.set.add(c) : this.classList.set.delete(c)}; }
  addEventListener(type, fn) { this.events[type] = fn; }
  setPointerCapture() {}
  querySelector() { return new Element('child'); }
}
const elements = new Map();
const $ = id => { if (!elements.has(id)) elements.set(id, new Element(id)); return elements.get(id); };
const dirs = ['adelante_izquierda', 'adelante', 'adelante_derecha', 'izquierda', 'derecha', 'atras_izquierda', 'atras', 'atras_derecha'];
const buttons = dirs.map(d => { const b = new Element('dir-' + d); b.dataset.dir = d; return b; });
let now = 0; const timers = [];
function schedule(fn, ms, repeat) { const t = {fn, due: now + ms, ms, repeat, alive: true}; timers.push(t); return t; }
function advance(ms) {
  const end = now + ms;
  for (;;) {
    const next = timers.filter(t => t.alive && t.due <= end).sort((a, b) => a.due - b.due)[0];
    if (!next) break;
    now = next.due;
    if (next.repeat) next.due += next.ms; else next.alive = false;
    next.fn();
  }
  now = end;
}
const calls = [], fetches = [];
const ctx = {
  $, console, Math, Object, String, Set, JSON, Promise,
  setText: (el, t) => { el.textContent = t; }, showError: () => {}, dismissError: () => {},
  action: async task => { try { return await task(); } catch (e) {} }, refresh: async () => {},
  request: async (url, body) => { calls.push({url, body}); return {state: 'INACTIVO', token: 'token'}; },
  fetch: async (url, opts) => { fetches.push({url, opts}); return {json: async () => ({})}; },
  latestVision: null,
  document: {hidden: false, activeElement: null, addEventListener: (t, f) => listeners.set('doc:' + t, f),
    querySelectorAll: sel => sel.includes('[data-dir]') ? buttons : []},
  window: {controlToken: 'token', addEventListener: (t, f) => listeners.set('win:' + t, f)},
  setTimeout: (fn, ms) => schedule(fn, ms, false), clearTimeout: t => { if (t) t.alive = false; },
  setInterval: (fn, ms) => schedule(fn, ms, true),
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync('frontend/js/motion.js', 'utf8'), ctx);
ctx.window.renderMotion = () => {};
const flush = () => new Promise(r => setImmediate(r));
const forward = buttons[1];
(async () => {
  ctx.window.controlToken = 'token';
  vm.runInContext('window.controlToken = "token"', ctx);
  // Toque corto: un solo paso, sin hold.
  forward.events.pointerdown({preventDefault() {}, pointerId: 1});
  advance(200);
  forward.events.pointerup({});
  await flush();
  const steps = calls.filter(c => c.url === '/api/motion/step');
  assert.equal(steps.length, 1);
  assert.equal(JSON.stringify(steps[0].body), JSON.stringify({direction: 'adelante', hold: false}));
  // Mantener: hold=true y latidos frecuentes (<500 ms) mientras se mantiene.
  calls.length = 0;
  forward.events.pointerdown({preventDefault() {}, pointerId: 1});
  advance(400); await flush();
  for (let i = 0; i < 6; i++) { advance(150); await flush(); }
  const holds = calls.filter(c => c.url === '/api/motion/step' && c.body.hold);
  assert.ok(holds.length >= 4, 'latidos durante el mantener: ' + holds.length);
  forward.events.pointerup({});
  await flush();
  assert.equal(calls.at(-1).url, '/api/motion/release');
  const before = calls.length;
  advance(1000); await flush();
  assert.equal(calls.filter(c => c.url === '/api/motion/step').length, calls.slice(0, before).filter(c => c.url === '/api/motion/step').length,
    'sin latidos después de soltar');
  // STOP y EMERGENCIA no dependen del lease.
  vm.runInContext('window.controlToken = null', ctx);
  vm.runInContext('motionStop(); motionEmergency()', ctx);
  assert.equal(fetches.map(f => f.url).join(), '/api/motion/stop,/api/motion/emergency');
  assert.ok(fetches.every(f => !f.opts.headers), 'sin token');
  // Perder el foco durante un mantener suelta el control.
  vm.runInContext('window.controlToken = "token"', ctx);
  forward.events.pointerdown({preventDefault() {}, pointerId: 1});
  advance(400); await flush();
  listeners.get('win:blur')();
  await flush();
  assert.equal(calls.at(-1).url, '/api/motion/release');
  console.log('Panel de movimiento: toque, mantener con latidos, soltar, STOP sin lease y pérdida de foco correctos.');
})().catch(e => { console.error(e); process.exitCode = 1; });
