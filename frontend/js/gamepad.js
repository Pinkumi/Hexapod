/* Control tipo PlayStation conectado a la laptop (USB o Bluetooth), leído por el navegador.
   Reutiliza el D-pad del panel: mismo lease, mismos latidos de 500 ms y mismo STOP.
   Desactivado por defecto: hay que marcar «Usar control». */
const PAD = {
  CROSS: 0, CIRCLE: 1, SQUARE: 2, TRIANGLE: 3, L1: 4, R1: 5, L2: 6, R2: 7, SHARE: 8, OPTIONS: 9,
  UP: 12, DOWN: 13, LEFT: 14, RIGHT: 15,
};
const STICK_DEADZONE = .55, TRIGGER_PRESSED = .8;
const SECTORS = ['derecha', 'adelante_derecha', 'adelante', 'adelante_izquierda', 'izquierda', 'atras_izquierda', 'atras', 'atras_derecha'];
let padIndex = null, padDirection = null, padPrevious = [];

function stickDirection(x, y) {
  if (Math.hypot(x, y) < STICK_DEADZONE) return null;
  const angle = Math.atan2(-y, x);                      // arriba del stick = adelante del robot
  return SECTORS[(Math.round(angle / (Math.PI / 4)) + 8) % 8];
}
function padPressed(pad, index) {
  const b = pad.buttons[index];
  return Boolean(b && (b.pressed || b.value > TRIGGER_PRESSED));
}
function padRelease() {
  if (padDirection) releaseDirection(padDirection);
  padDirection = null;
}
function padStatus(text, state) {
  const el = $('#padStatus');
  if (!el) return;
  setText(el, text);
  el.dataset.state = state;
}
function pollGamepad() {
  if (!navigator.getGamepads) return padStatus('Este navegador no permite leer controles', 'off');
  if (!window.isSecureContext) return padStatus('Abre el panel como http://localhost:8000 (reenvío de puerto de VS Code) para usar el control', 'off');
  const pad = [...navigator.getGamepads()].find(p => p && p.connected);
  if (!pad) { padRelease(); padPrevious = []; padIndex = null; return padStatus('Control no detectado: conéctalo y pulsa un botón', 'off'); }
  padIndex = pad.index;
  const enabled = $('#padEnabled').checked;
  padStatus(`${enabled ? 'Activo' : 'Detectado (sin usar)'} · ${pad.id.slice(0, 48)}${pad.mapping === 'standard' ? '' : ' · mapeo no estándar'}`, enabled ? 'on' : 'idle');
  const now = pad.buttons.map((_, i) => padPressed(pad, i)), before = padPrevious;
  const edge = i => now[i] && !before[i];
  padPrevious = now;
  // STOP y EMERGENCIA funcionan aunque el control no esté activado para conducir.
  if (now[PAD.L2] && now[PAD.R2] && (edge(PAD.L2) || edge(PAD.R2))) { padRelease(); motionEmergency(); return; }
  if (edge(PAD.CIRCLE)) { padRelease(); motionStop(); return; }
  if (!enabled || $('#movimiento').hidden || document.hidden || window.servoTestActive) { padRelease(); return; }
  // Stick izquierdo: 8 direcciones, toque = un paso, mantener = continuo.
  const direction = stickDirection(pad.axes[0] || 0, pad.axes[1] || 0);
  if (!direction) padRelease();
  else if (!padDirection) { padDirection = direction; pressDirection(direction); }
  // Cambiar de dirección exige volver al centro: evita órdenes cruzadas a mitad de un paso.
  if (edge(PAD.L1)) motionTurn(1);
  if (edge(PAD.R1)) motionTurn(-1);
  if (edge(PAD.UP)) motionAction('subir');
  if (edge(PAD.DOWN)) motionAction('bajar');
  if (edge(PAD.TRIANGLE)) motionAction('levantarse');
  if (edge(PAD.SQUARE)) motionAction('agacharse');
  if (edge(PAD.OPTIONS)) motionAction('saludar', {leg: +$('#waveLeg').value});
}
window.addEventListener('gamepaddisconnected', () => { padRelease(); padPrevious = []; });
$('#padEnabled').addEventListener('change', () => { if (!$('#padEnabled').checked) padRelease(); });
setInterval(pollGamepad, 50);
