/* Calibración y preparación física. El servidor decide qué falta; aquí solo se edita y se pide. */
let calView = null;
const JOINT_LABEL = {coxa: 'Coxa', femur: 'Fémur', tibia: 'Tibia', pan: 'Pan', tilt: 'Tilt'};
const MOUNT_LABEL = {original: 'Diagrama original (113)', actual: 'Actual (154)', recomendado: 'Recomendado (110,8)', medido: 'Medido'};

function calShowError(message) { setText($('#calError'), message || ''); }
async function calRequest(url, body, keyed = false) {
  const headers = {'Content-Type': 'application/json', 'X-Control-Token': window.controlToken || ''};
  if (keyed) headers['X-Servo-Key'] = $('#calKey').value;
  const response = await fetch(url, {method: body === undefined ? 'GET' : 'POST', headers, body: body === undefined ? undefined : JSON.stringify(body)});
  const data = await response.json();
  if (!response.ok) throw new Error(Array.isArray(data.detail) ? data.detail.map(d => d.msg).join('. ') : data.detail || 'HTTP ' + response.status);
  return data;
}
async function calCall(url, body, keyed = false) {
  try {
    calShowError('');
    const data = await calRequest(url, body, keyed);
    if (data.config) { calView = data; renderCalibration(); }
    else if (data.state) { window.renderMotion(data); await loadCalibration(); }
    return data;
  } catch (e) { calShowError(e.message); }
}
async function loadCalibration() {
  try { calView = await calRequest('/api/motion/config'); renderCalibration(); }
  catch (e) { calShowError(e.message); }
}
window.addEventListener('hexavision:view', () => { if (!$('#calibracion').hidden) loadCalibration(); });
document.addEventListener('DOMContentLoaded', () => { if (!$('#calibracion').hidden) loadCalibration(); });

function jointLabel(name) {
  if (name.startsWith('head_')) return 'Cabeza · ' + JOINT_LABEL[name.slice(5)];
  const [leg, joint] = name.split('_');
  return 'Pata ' + leg.slice(3) + ' · ' + JOINT_LABEL[joint];
}
function renderCalibration() {
  if (!calView) return;
  const c = calView.config;
  const list = $('#calBlockers');
  list.replaceChildren(...(calView.blockers.length ? calView.blockers : ['Todo confirmado: el modo físico se puede seleccionar con la clave local.']).map(text => {
    const li = document.createElement('li'); li.textContent = text; li.className = calView.blockers.length ? 'blocked' : 'ok'; return li;
  }));
  if (calView.error) calShowError(calView.error);
  // Montajes de tibia
  $('#calMounts').innerHTML = c.mounts.map((m, i) => `<tr>
    <th>${i + 1}</th>
    <td><select id="mount${i}">${Object.entries(MOUNT_LABEL).map(([k, v]) => `<option value="${k}"${m.mount === k ? ' selected' : ''}>${v}</option>`).join('')}</select></td>
    <td><input id="mountPhi${i}" type="number" step=".1" min="60" max="180" value="${m.phi_tibia}"></td>
    <td><label><input id="mountOk${i}" type="checkbox"${m.confirmed ? ' checked' : ''}> Montada</label></td>
    <td><button onclick="saveMount(${i + 1})">Guardar</button></td></tr>`).join('');
  // Articulaciones
  $('#calJoints').innerHTML = Object.entries(c.joints).map(([name, j]) => `<tr data-joint="${name}" class="${j.confirmed ? 'confirmed' : ''}">
    <th>${jointLabel(name)}</th>
    <td><select data-k="sign"><option value="0"${j.sign == null ? ' selected' : ''}>Sin calibrar</option><option value="1"${j.sign === 1 ? ' selected' : ''}>+1</option><option value="-1"${j.sign === -1 ? ' selected' : ''}>−1</option></select></td>
    <td><input data-k="trim_deg" type="number" step=".5" min="-15" max="15" value="${j.trim_deg}"></td>
    <td><input data-k="us_per_degree" type="number" step=".1" min="5" max="15" value="${j.us_per_degree}"></td>
    <td><input data-k="pulse_at_90_us" type="number" step="1" min="1000" max="2000" value="${j.pulse_at_90_us}"></td>
    <td class="muted">${j.servo_min_deg}–${j.servo_max_deg}° servo · ${j.pulse_min_us}–${j.pulse_max_us} µs</td>
    <td class="pair"><input data-k="geo_min_deg" type="number" step="1" min="0" max="180" value="${j.geo_min_deg}"><input data-k="geo_max_deg" type="number" step="1" min="0" max="180" value="${j.geo_max_deg}"></td>
    <td><input data-k="approve_new_limits" type="checkbox"${j.new_limits_approved ? ' checked' : ''} aria-label="Aprobar límites nuevos"></td>
    <td><input data-k="confirmed" type="checkbox"${j.confirmed ? ' checked' : ''} aria-label="Signo y trim confirmados"></td>
    <td><button onclick="saveJoint('${name}')">Guardar</button></td></tr>`).join('');
  // Baterías y otros
  const b = c.battery;
  const fill = (id, value) => { if (document.activeElement !== $(id)) $(id).value = value ?? ''; };
  fill('#adcCtrlCh', b.ctrl?.channel ?? 0); fill('#adcCtrlScale', b.ctrl?.full_scale_v); fill('#adcCtrlOff', b.ctrl?.offset_v ?? 0);
  fill('#adcLoadCh', b.load?.channel ?? 4); fill('#adcLoadScale', b.load?.full_scale_v); fill('#adcLoadOff', b.load?.offset_v ?? 0);
  fill('#batWarn', b.warn_v); fill('#batCritical', b.critical_v); fill('#batRearm', b.rearm_v);
  $('#adcVerified').checked = b.adc_verified;
  if (document.activeElement !== $('#ctrlSource')) $('#ctrlSource').value = b.ctrl_source || 'adc';
  toggleCtrlFields();
  fill('#calFloor', c.motion.floor_hip_height_mm);
  $('#calEcho').checked = c.obstacle.ultrasonic_levels_verified;
  $('#calImu').checked = c.safety.imu_calibrated;
  renderGroups();
}
function renderGroups() {
  const physical = motionState?.mode === 'FISICO', enabled = motionState?.output?.enabled ?? 0;
  const groups = ['leg1', 'leg2', 'leg3', 'leg4', 'leg5', 'leg6', 'head'];
  const html = groups.map(g => `<button onclick="activateGroup('${g}')"${physical ? '' : ' disabled'}>${g === 'head' ? 'Cabeza' : 'Pata ' + g.slice(3)}</button>`).join('') +
    `<span class="muted small-print">${physical ? enabled + ' de 20 salidas activas' : 'Disponible en modo FÍSICO'}</span>`;
  const box = $('#calGroups');
  if (box.dataset.html !== html) { box.innerHTML = html; box.dataset.html = html; }
}
function saveJoint(name) {
  const row = document.querySelector(`#calJoints tr[data-joint="${name}"]`);
  const value = k => row.querySelector(`[data-k="${k}"]`);
  const body = {sign: +value('sign').value, trim_deg: +value('trim_deg').value, us_per_degree: +value('us_per_degree').value,
    pulse_at_90_us: +value('pulse_at_90_us').value, approve_new_limits: value('approve_new_limits').checked};
  const j = calView.config.joints[name];
  if (+value('geo_min_deg').value !== j.geo_min_deg) body.geo_min_deg = +value('geo_min_deg').value;
  if (+value('geo_max_deg').value !== j.geo_max_deg) body.geo_max_deg = +value('geo_max_deg').value;
  body.confirmed = value('confirmed').checked;
  return calCall('/api/motion/config/joint/' + name, body);
}
function saveMount(leg) {
  const i = leg - 1, mount = $('#mount' + i).value;
  return calCall('/api/motion/config/mount/' + leg, {mount, phi_tibia: mount === 'medido' ? +$('#mountPhi' + i).value : null,
    confirmed: $('#mountOk' + i).checked});
}
function toggleCtrlFields() {
  const usb = $('#ctrlSource').value === 'usb';
  for (const id of ['#adcCtrlCh', '#adcCtrlScale', '#adcCtrlOff']) $(id).disabled = usb;
}
function saveBattery() {
  const channel = (ch, scale, off) => ($(scale).value ? {channel: +$(ch).value, full_scale_v: +$(scale).value, offset_v: +$(off).value} : null);
  const usb = $('#ctrlSource').value === 'usb';
  return calCall('/api/motion/config/battery', {ctrl_source: $('#ctrlSource').value,
    ctrl: usb ? null : channel('#adcCtrlCh', '#adcCtrlScale', '#adcCtrlOff'),
    load: channel('#adcLoadCh', '#adcLoadScale', '#adcLoadOff'), adc_verified: $('#adcVerified').checked,
    warn_v: +$('#batWarn').value, critical_v: +$('#batCritical').value, rearm_v: +$('#batRearm').value});
}
function saveMisc() {
  return calCall('/api/motion/config/misc', {floor_hip_height_mm: +$('#calFloor').value,
    ultrasonic_levels_verified: $('#calEcho').checked, imu_calibrated: $('#calImu').checked});
}
function setPhysical(enable) {
  return calCall('/api/motion/mode', {mode: enable ? 'FISICO' : 'SIMULACION', secured: $('#calSecured').checked}, enable);
}
function activateGroup(group) {
  return calCall('/api/motion/activate', {group, supported: $('#calSupported').checked}, true);
}
setInterval(() => { if (!$('#calibracion').hidden) renderGroups(); }, 1000);
