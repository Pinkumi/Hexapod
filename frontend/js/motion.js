/* Panel de movimiento. El servidor valida todo; aquí solo se piden acciones. */
window.controlToken = null;
let motionState = null, holdDirection = null, holdTimer = null, holdBusy = false, renewing = false;
const DIR_KEYS = {w: 'adelante', s: 'atras', a: 'izquierda', d: 'derecha', q: 'adelante_izquierda',
  e: 'adelante_derecha', z: 'atras_izquierda', c: 'atras_derecha'};
const HOLD_DELAY_MS = 380, HEARTBEAT_MS = 150;

function takeControl() {
  return action(async () => {
    const r = await request('/api/control/claim', {token: window.controlToken});
    window.controlToken = r.token;
    await refresh();
  });
}
setInterval(async () => {
  if (!window.controlToken || document.hidden || renewing) return;
  renewing = true;
  try { window.controlToken = (await request('/api/control/claim', {token: window.controlToken})).token; }
  catch (e) { window.controlToken = null; endHold(false); setText($('#movLease'), e.message); }
  finally { renewing = false; }
}, 700);

async function motionCall(path, body = {}) {
  return action(async () => {
    const data = await request(path, body);
    if (data && data.state) window.renderMotion(data);
    return data;
  });
}
/* STOP y EMERGENCIA no dependen del lease ni de la visión: siempre se envían. */
function motionStop() {
  endHold(false);
  fetch('/api/motion/stop', {method: 'POST'}).then(r => r.json()).then(d => d.state && window.renderMotion(d)).catch(e => showError(e.message));
}
function motionEmergency() {
  endHold(false);
  fetch('/api/motion/emergency', {method: 'POST'}).then(r => r.json()).then(d => d.state && window.renderMotion(d)).catch(e => showError(e.message));
}
function motionAction(name, params = {}) { return motionCall('/api/motion/action', {name, params}); }
function motionTurn(sign) {
  const degrees = Math.abs(+$('#turnDeg').value || 0) * sign;
  return motionAction('girar', {degrees});
}
function saveMotionSettings() {
  return motionCall('/api/motion/settings', {speed_factor: +$('#movSpeed').value / 100,
    step_mm: +$('#parStep').value, lift_mm: +$('#parLift').value, turn_per_cycle_deg: +$('#parTurn').value});
}
$('#movSpeed').addEventListener('input', () => setText($('#movSpeedOut'), $('#movSpeed').value + ' %'));
$('#movSpeed').addEventListener('change', () => motionCall('/api/motion/settings', {speed_factor: +$('#movSpeed').value / 100}));

function applySimSensors() {
  const obstacle = +$('#simObstacle').value;
  return motionCall('/api/motion/sim/sensors', {
    ctrl_v: +$('#simCtrl').value, load_v: +$('#simLoad').value, load_sag_v: +$('#simSag').value,
    ctrl_valid: !$('#simCtrlBad').checked, load_valid: !$('#simLoadBad').checked,
    imu_available: !$('#simNoImu').checked, roll_deg: +$('#simRoll').value, pitch_deg: +$('#simPitch').value,
    ultrasonic_valid: !$('#simNoEcho').checked, free_distance_cm: +$('#simFree').value,
    obstacles: obstacle > 0 ? [{angle_deg: 0, width_deg: 30, distance_cm: obstacle}] : []});
}

/* Toque = un paso; mantener = latidos cada 150 ms hasta soltar (el servidor para a los 500 ms sin latido). */
async function sendStep(direction, hold) {
  try {
    const data = await request('/api/motion/step', {direction, hold});
    window.renderMotion(data);
    return true;
  } catch (e) { showError(e.message); return false; }
}
function pressDirection(direction) {
  if (holdTimer || holdDirection) return;
  dismissError();
  holdTimer = setTimeout(async () => {
    holdTimer = null;
    holdDirection = direction;
    if (!await sendStep(direction, true)) holdDirection = null;
  }, HOLD_DELAY_MS);
}
function releaseDirection(direction) {
  if (holdTimer) {             // toque corto: un solo paso
    clearTimeout(holdTimer);
    holdTimer = null;
    sendStep(direction, false);
  } else endHold(true);
}
function endHold(notify) {
  if (holdTimer) { clearTimeout(holdTimer); holdTimer = null; }
  const was = holdDirection;
  holdDirection = null;
  document.querySelectorAll('#dpad [data-dir]').forEach(b => b.classList.remove('held'));
  if (was && notify && window.controlToken) request('/api/motion/release', {}).catch(() => {});
}
setInterval(async () => {
  if (!holdDirection || holdBusy) return;
  holdBusy = true;
  try { if (!await sendStep(holdDirection, true)) endHold(false); } finally { holdBusy = false; }
}, HEARTBEAT_MS);

for (const button of document.querySelectorAll('#dpad [data-dir]')) {
  const dir = button.dataset.dir;
  button.addEventListener('pointerdown', e => { e.preventDefault(); button.setPointerCapture(e.pointerId); button.classList.add('held'); pressDirection(dir); });
  button.addEventListener('pointerup', () => { button.classList.remove('held'); releaseDirection(dir); });
  button.addEventListener('pointercancel', () => endHold(true));
  button.addEventListener('lostpointercapture', () => { if (holdDirection) endHold(true); });
  button.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); sendStep(dir, false); } });
}
const pressedKeys = new Set();
window.addEventListener('keydown', e => {
  if ($('#movimiento').hidden || /^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName) || window.servoTestActive) return;
  const key = e.key.toLowerCase();
  if (e.code === 'Space') { e.preventDefault(); motionStop(); return; }
  if (DIR_KEYS[key] && !pressedKeys.has(key)) { e.preventDefault(); pressedKeys.add(key); pressDirection(DIR_KEYS[key]); }
});
window.addEventListener('keyup', e => {
  const key = e.key.toLowerCase();
  if (pressedKeys.delete(key) && DIR_KEYS[key]) releaseDirection(DIR_KEYS[key]);
});
window.addEventListener('blur', () => { pressedKeys.clear(); endHold(true); });
document.addEventListener('visibilitychange', () => { if (document.hidden) endHold(true); });
window.addEventListener('hexavision:view', () => {
  if ($('#movimiento').hidden) endHold(true);
  else if (motionState) window.renderMotion(motionState);
});

/* ---- Telemetría ---- */
const STATE_TEXT = {DESARMADO: 'Desarmado', INACTIVO: 'Inactivo', MANUAL: 'Manual', SIGUIENDO: 'Siguiendo',
  PAUSADO_PALMA: 'Pausado por palma', EVITANDO: 'Evitando obstáculo', ACCION: 'Acción', BLOQUEADO: 'Bloqueado'};
function volts(v) { return v == null ? '—' : v.toFixed(2) + ' V'; }
function renderGauge(id, b) {
  const g = $(id);
  setText(g.querySelector('b'), volts(b.filtered));
  g.querySelector('meter').value = b.filtered ?? 0;
  g.dataset.status = b.status;
  setText(g.querySelector('small'), {OK: 'Correcta', BAJA: 'Baja: aviso', CRITICA: 'Crítica', INVALIDA: 'Lectura inválida', SIN_DATOS: 'Sin lectura'}[b.status] || b.status);
}
window.renderMotion = function(m) {
  motionState = m;
  const dock = $('#dockState');
  setText(dock, (STATE_TEXT[m.state] || m.state) + ' · ' + (m.mode === 'FISICO' ? 'FÍSICO' : 'SIM'));
  dock.dataset.state = m.emergency ? 'EMERGENCIA' : m.state;
  document.body.dataset.motion = m.mode;
  if ($('#movimiento').hidden) return;
  $('#movStatusStrip').dataset.state = m.emergency ? 'EMERGENCIA' : m.state;
  setText($('#movState'), (m.emergency ? 'EMERGENCIA · ' : '') + (STATE_TEXT[m.state] || m.state) + (m.block_reason ? ' · ' + m.block_reason : ''));
  setText($('#movReason'), m.stop_reason || '—');
  setText($('#movAction'), m.action ? `${m.action.name} · ${m.segment || ''} · quedan ${m.remaining_s} s${m.stopping ? ' · terminando de apoyar' : ''}` :
    `Postura: ${{PISO: 'en el piso', DE_PIE: 'de pie', INTERMEDIA: 'intermedia', DESCONOCIDA: 'desconocida'}[m.posture] || m.posture} · altura ${m.body_dz >= 0 ? '+' : ''}${m.body_dz} mm`);
  $('#movNotice').hidden = !m.notice;
  setText($('#movNotice'), m.notice || '');
  const own = m.controller.owned && window.controlToken;
  setText($('#movLease'), own ? `Este navegador controla el robot · lease ${m.controller.owner_remaining_s} s` :
    m.controller.owned ? 'Otro cliente tiene el control. STOP y EMERGENCIA siguen disponibles.' : 'Sin control. Pulsa Tomar control.');
  $('#modeSim').dataset.active = String(m.mode !== 'FISICO');
  $('#modePhys').dataset.active = String(m.mode === 'FISICO');
  setText($('#movModeTag'), m.mode === 'FISICO' ? '⚠ Modo físico' : 'Simulación');
  setText($('#movBlockers'), m.physical_blockers.length ? 'Físico bloqueado: ' + m.physical_blockers.join(' · ') : 'Requisitos del modo físico completos.');
  for (const button of document.querySelectorAll('#dpad [data-dir]')) {
    const info = m.directions?.[button.dataset.dir];
    button.classList.toggle('unseen', info ? !info.seen : false);
    button.title = info && !info.seen ? `Zona no vista: paso corto de ${info.length} mm` : '';
  }
  const s = m.settings;
  if (document.activeElement !== $('#movSpeed')) { $('#movSpeed').value = Math.round(s.speed_factor * 100); setText($('#movSpeedOut'), $('#movSpeed').value + ' %'); }
  for (const [id, key] of [['#parStep', 'step_mm'], ['#parLift', 'lift_mm'], ['#parTurn', 'turn_per_cycle_deg']])
    if (document.activeElement !== $(id)) $(id).value = s[key];
  if (m.battery.ctrl_source === 'usb') {
    const g = $('#gaugeCtrl'), st = m.battery.ctrl.status;
    setText(g.querySelector('span'), 'CTRL · USB-C');
    setText(g.querySelector('b'), st === 'USB_OK' ? 'OK' : st === 'USB_BAJO_VOLTAJE' ? 'BAJO V' : '—');
    g.querySelector('meter').value = st === 'USB_OK' ? 8 : 0;
    g.dataset.status = st === 'USB_OK' ? 'OK' : st === 'USB_BAJO_VOLTAJE' ? 'CRITICA' : 'SIN_DATOS';
    setText(g.querySelector('small'), st === 'USB_OK' ? 'Raspberry sin bajo voltaje' : st === 'USB_BAJO_VOLTAJE' ? 'Raspberry con bajo voltaje' : 'Sin lectura');
  } else {
    setText($('#gaugeCtrl').querySelector('span'), 'CTRL');
    renderGauge('#gaugeCtrl', m.battery.ctrl);
  }
  renderGauge('#gaugeLoad', m.battery.load);
  setText($('#telDistance'), m.ultrasonic.cm != null ? Math.round(m.ultrasonic.cm) + ' cm' : 'Desconocida');
  const a = m.avoidance;
  const sides = r => Object.entries(r.readings || {}).map(([k, v]) => `${k} ${v == null ? '¿?' : Math.round(v) + ' cm'}`).join(' · ');
  setText($('#telObstacle'), !a ? '—' : a.phase === 'scan' ? 'Mirando a los lados… ' + sides(a.scanning || {}) :
    a.phase === 'pending' ? 'Apuntando la cabeza para medir' : a.phase === 'lateral' ? `Paso lateral ${a.lateral_steps}/2` :
    a.phase === 'remeasure' ? 'Volviendo a medir el frente' :
    a.result ? `Libre: ${a.result.free.join(', ') || 'ninguno'} (${sides(a.result)}). Costados y atrás: zona no vista` : `Umbral ${a.stop_cm} cm`);
  setText($('#telTilt'), m.imu?.available ? `roll ${(+m.imu.roll).toFixed(1)}° · pitch ${(+m.imu.pitch).toFixed(1)}°` : 'IMU no disponible');
  setText($('#telMinLoad'), volts(m.battery.motion_min_load_v ?? m.battery.last_motion_min_load_v));
  const v = latestVision;
  setText($('#telFps'), v?.enabled ? v.fps + ' FPS' : 'IA apagada');
  setText($('#telAge'), v?.age_seconds != null && v.enabled ? Math.round(v.age_seconds * 1000) + ' ms' : '—');
  setText($('#telGesture'), m.gestures?.last ? m.gestures.last.label : m.gestures?.candidate ? (GESTURE_NAMES[m.gestures.candidate.label] || m.gestures.candidate.label) + '…' : 'ninguno');
  setText($('#telJitter'), `${m.controller.hz} Hz · jitter ${m.controller.jitter_ms} ms`);
  setText($('#telSource'), m.sensors_source || '—');
  const LED_NAMES = {emergencia: 'rojo parpadeo rápido', bateria_critica: 'rojo parpadeo lento', bloqueado: 'rojo fijo',
    evitando: 'naranja escáner', siguiendo: 'verde en cascada', pausado: 'verde respirando', manual: 'azul en cascada',
    accion: 'morado en cascada', saludo: 'arcoíris', inactivo: 'azul respirando', desarmado: 'blanco tenue respirando'};
  setText($('#telLeds'), m.leds ? (LED_NAMES[m.leds.pattern] || m.leds.pattern) + (m.leds.warn ? ' · LED 7 naranja (batería)' : '') +
    ' · si el servicio no recibe nada: ámbar' : '—');
  $('#simCard').hidden = m.mode === 'FISICO';
  renderFollow(m);
  renderLegTable(m);
  drawLegs(m);
  setText($('#movEvents'), m.events.map(e => e.message).reverse().join('\n'));
};

function renderLegTable(m) {
  const body = $('#legTable');
  const joints = Object.fromEntries(m.joints.map(j => [j.name, j]));
  const rows = [];
  for (let leg = 1; leg <= 6; leg++) {
    const cells = ['coxa', 'femur', 'tibia'].map(k => {
      const j = joints[`leg${leg}_${k}`];
      return `<td class="${j.near_limit ? 'near' : ''}" title="Límite ${j.min ?? '—'}–${j.max ?? '—'}°">${j.angle == null ? '—' : j.angle.toFixed(1) + '°'}</td>`;
    });
    rows.push(`<tr><th>${leg}</th>${cells.join('')}</tr>`);
  }
  const html = rows.join('');
  if (body.dataset.html !== html) { body.innerHTML = html; body.dataset.html = html; }
}

function drawLegs(m) {
  const canvas = $('#legCanvas'), c = canvas.getContext('2d'), W = canvas.width, H = canvas.height;
  const scale = 0.72, cx = W / 2, cy = H / 2 + 6;
  const P = ([x, y]) => [cx - y * scale, cy - x * scale];   // X al frente (arriba), Y a la izquierda
  c.clearRect(0, 0, W, H);
  c.fillStyle = '#0f1d3d'; c.fillRect(0, 0, W, H);
  c.fillStyle = 'rgba(255,255,255,.06)';
  for (let x = 4; x < W; x += 10) for (let y = 4; y < H; y += 10) c.fillRect(x, y, 1.4, 1.4);
  const hips = [[-110.4, 58.4], [0, 90.8], [110.4, 58.4], [110.4, -58.4], [0, -90.8], [-110.4, -58.4]];
  c.beginPath(); hips.forEach((h, i) => { const [x, y] = P(h); i ? c.lineTo(x, y) : c.moveTo(x, y); }); c.closePath();
  c.fillStyle = '#d8283b'; c.strokeStyle = '#000'; c.lineWidth = 3; c.fill(); c.stroke();
  const ground = Math.min(...m.feet.map(f => f[2]));
  const joints = Object.fromEntries(m.joints.map(j => [j.name, j]));
  m.feet.forEach((f, i) => {
    const [hx, hy] = P(hips[i]), [fx, fy] = P(f);
    const near = ['coxa', 'femur', 'tibia'].some(k => joints[`leg${i + 1}_${k}`].near_limit);
    const lifted = f[2] > ground + 2;
    c.strokeStyle = near ? '#ff9f1c' : '#f6f3e9'; c.lineWidth = 6;
    c.beginPath(); c.moveTo(hx, hy); c.lineTo(fx, fy); c.stroke();
    c.fillStyle = lifted ? '#ffce45' : '#3fd0ff'; c.strokeStyle = '#000'; c.lineWidth = 2;
    c.beginPath(); c.arc(fx, fy, lifted ? 11 : 8, 0, Math.PI * 2); c.fill(); c.stroke();
    c.fillStyle = '#000'; c.font = 'bold 11px system-ui'; c.textAlign = 'center'; c.textBaseline = 'middle'; c.fillText(String(i + 1), fx, fy);
  });
  const pan = ((m.head?.head_pan ?? 90) - 90) * Math.PI / 180, [hx, hy] = P([125, 0]);
  c.strokeStyle = '#ffce45'; c.lineWidth = 3; c.beginPath(); c.moveTo(hx, hy);
  c.lineTo(hx - Math.sin(pan) * 46, hy - Math.cos(pan) * 46); c.stroke();
  c.fillStyle = '#ffce45'; c.font = 'italic 800 15px "Barlow Condensed", sans-serif'; c.textAlign = 'center';
  c.fillText('FRENTE ▲ CABEZA', cx, 16);
  c.textAlign = 'left'; c.fillStyle = '#f6f3e9'; c.font = '12px system-ui';
  c.fillText(m.mode === 'FISICO' ? 'COMANDADO (FÍSICO)' : 'SIMULACIÓN', 10, H - 10);
}

/* ---- Seguimiento ---- */
async function followCall(action) { return motionCall('/api/motion/follow', {action}); }
async function followStart() {
  return action(async () => {
    if (!latestVision?.enabled) throw new Error('Activa primero la cámara y la IA en el Panel general');
    if (latestVision.profile !== 'SEGUIMIENTO') {
      await request('/api/vision/settings', {profile: 'SEGUIMIENTO', confidence: latestVision.confidence,
        classes: [...new Set([...(latestVision.classes || []), 'person'])]});
      setText($('#followState'), 'Perfil SEGUIMIENTO activado; esperando 3 s de detecciones…');
      await new Promise(r => setTimeout(r, 3200));
    }
    window.renderMotion(await request('/api/motion/follow', {action: 'start'}));
  });
}
function followCalibrate() {
  return motionCall('/api/motion/follow/calibrate', {distance_m: +$('#followCalDist').value});
}
function renderFollow(m) {
  const f = m.follow;
  if (!f) return;
  const fmt = v => v == null ? '—' : v.toFixed(2) + ' m';
  setText($('#followTarget'), f.target_id == null ? '—' : 'ID ' + f.target_id + (f.paused ? ' (pausa)' : ''));
  setText($('#followBearing'), f.bearing_deg == null ? '—' : `${Math.abs(f.bearing_deg).toFixed(0)}° ${f.bearing_deg >= 0 ? 'izquierda' : 'derecha'}`);
  setText($('#followImage'), fmt(f.distance_image_m) + (f.image_estimate === 'altura' ? '' : ' · por ancho'));
  setText($('#followUltra'), fmt(f.distance_ultrasonic_m));
  setText($('#followState'), f.active ? (f.paused ? 'En pausa por palma abierta: 👌 o Reanudar para seguir a la misma persona.' : `Siguiendo; se detiene a ${f.stop_distance_m} m.`) :
    (f.reason ? 'Último: ' + f.reason : f.vision_problem ? 'No disponible: ' + f.vision_problem : 'Listo para seguir.') +
    (f.distance_calibrated ? '' : ' Distancia sin calibrar (obligatoria en modo físico).'));
  if (document.activeElement !== $('#followTurn')) $('#followTurn').checked = f.body_turn;
  const g = m.gestures || {};
  setText($('#followGesture'), g.candidate && !g.candidate.latched ? `${GESTURE_NAMES[g.candidate.label] || g.candidate.label} · ${g.candidate.held_s}/${g.candidate.needed_s} s` :
    g.last ? `${g.last.label} → ${g.last.result}` : g.ignored ? `${g.ignored.label}: ${g.ignored.reason}` : 'ninguno (✋ pausa · 👌 reanuda · ✌️ saluda · 👉👈 paso · 👇☝️ altura)');
}
