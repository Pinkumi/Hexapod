/* El banco solo emite PWM tras preparar y autorizar el canal seleccionado. */
let stSnapshot = null;
let stNonce = null;
let stReceived = 0;
let stRequests = 0;
let stLayout = '';
const stOptions = new Map();

const stChecks = {
  servo_voltage_compatible: 'Voltaje compatible con este servo',
  usb_ctrl_supply_checked: 'USB-C y CTRL comprobados, sin fuentes en conflicto',
  polarity_checked: 'Polaridad de los conectores comprobada',
  common_ground_checked: 'Masa común comprobada',
  unloaded_and_secured: 'Servo sujeto y sin carga, o robot sostenido',
  free_travel: 'Recorrido libre de cables y obstáculos',
  physical_cutoff_accessible: 'Corte físico LOAD accesible',
  ctrl_power_on: 'CTRL alimentado',
  load_power_checked: 'Alimentación LOAD y salida del servo comprobadas'
};

for (const [key, label] of Object.entries(stChecks)) {
  const wrapper = document.createElement('label');
  const checkbox = document.createElement('input');
  checkbox.type = 'checkbox';
  checkbox.id = 'stc_' + key;
  wrapper.append(checkbox, document.createTextNode(' ' + label));
  $('#stChecklist').append(wrapper);
}

const stFields = {
  stReference: 'reference_angle', stReferenceUs: 'reference_us', stMin: 'minimum',
  stMax: 'maximum', stOffset: 'offset', stScale: 'us_per_degree', stChannel: 'channel',
  stAddress: 'address', stPulseMin: 'pulse_min', stPulseMax: 'pulse_max',
  stVelocity: 'max_velocity', stAcceleration: 'max_acceleration', stLeg: 'leg'
};
const stStateNames = {
  DISARMED: 'Desarmado', STOPPED: 'Detenido', READY_FOR_CALIBRATION: 'Referencia preparada',
  CALIBRATING: 'Prueba en curso', FAULT: 'Fallo', EMERGENCY_STOP: 'Parada de emergencia'
};
const stJointNames = {coxa: 'Coxa', femur: 'Fémur', tibia: 'Tibia', pan: 'Pan', tilt: 'Tilt'};
function stLabel(servo) {
  const group = servo.leg === null ? 'Cabeza' : 'Pata ' + servo.leg;
  return group + ' · ' + (stJointNames[servo.joint] || servo.joint);
}
function stIsChannel12(servo) {
  return servo?.name === 'leg2_coxa' && servo.address === 0x41 && servo.channel === 12;
}
function stCurrent() {
  return stSnapshot?.servos.find(servo => servo.name === $('#stServo').value);
}
function stHeaders() {
  return {'Content-Type': 'application/json', 'X-Control-Token': window.controlToken || '', 'X-Servo-Key': $('#stKey').value};
}
async function stAction(path, body = {}) {
  stRequests++;
  stButtons();
  try {
    const response = await fetch('/api/servo-tests' + path, {
      method: 'POST', headers: stHeaders(), body: JSON.stringify(body)
    });
    const data = await response.json();
    if (!response.ok) {
      const detail = Array.isArray(data.detail) ? data.detail.map(err => err.msg).join('. ') : data.detail;
      throw new Error(detail || 'HTTP ' + response.status);
    }
    setText($('#stError'), '');
    window.renderServoTests(data);
    return data;
  } catch (error) {
    setText($('#stError'), error.message);
    if ($('#servos').hidden) showError(error.message);
  } finally {
    stRequests--;
    stButtons();
  }
}
function stLoadForm() {
  const servo = stCurrent();
  if (!servo) return;
  for (const [id, key] of Object.entries(stFields)) $('#' + id).value = servo[key] ?? '';
  $('#stJoint').value = servo.joint;
  $('#stConnector').value = servo.connector;
  $('#stInvert').checked = servo.inverted;
  $('#stMappingChecked').checked = servo.mapping_checked;
  $('#stReferenceChecked').checked = servo.reference_checked;
}
function stClearConsent() {
  stNonce = null;
  for (const id of ['stAuthorize', 'stPositive', 'stNegative', 'stCorrect', 'stSecured', 'stReviewed']) {
    $('#' + id).checked = false;
  }
  $('#stNote').value = '';
}
function stSelectChannel() {
  stClearConsent();
  $('#stChannel12').checked = false;
  stLoadForm();
  stChannelSummary();
  stButtons();
}
function stChecklist() {
  const servo = stCurrent();
  const head = servo?.leg === null;
  const checklist = {
    servo_supply_v: Number($('#stVoltage').value),
    head_cable_slack: head && $('#stHeadSlack').checked,
    head_out_of_order_authorized: head && $('#stHeadEarly').checked,
    channel_12_diagnostic: stIsChannel12(servo) && $('#stChannel12').checked
  };
  for (const key of Object.keys(stChecks)) checklist[key] = $('#stc_' + key).checked;
  return checklist;
}
async function stSaveMapping() {
  const changes = {
    joint: $('#stJoint').value, connector: $('#stConnector').value, inverted: $('#stInvert').checked,
    mapping_checked: $('#stMappingChecked').checked, reference_checked: $('#stReferenceChecked').checked
  };
  for (const [id, key] of Object.entries(stFields)) {
    changes[key] = $('#' + id).value === '' ? null : Number($('#' + id).value);
  }
  if (await stAction('/mapping/' + $('#stServo').value, {changes})) {
    stSelectChannel();
  }
}
async function stPrepare() {
  if ($('#stPrepareButton').disabled) return;
  stClearConsent();
  const data = await stAction('/prepare', {servo: $('#stServo').value, checklist: stChecklist()});
  if (data) stNonce = data.authorization_id;
  stButtons();
}
async function stActivateReference() {
  if ($('#stActivate').disabled) return;
  const authorization = stNonce;
  stNonce = null;
  $('#stAuthorize').checked = false;
  await stAction('/activate-reference', {authorization_id: authorization, confirm_first_pulse: true});
}
function stMove(sign) {
  if ($(sign > 0 ? '#stPlus' : '#stMinus').disabled) return;
  return stAction('/move', {delta: sign * Number($('#stStep').value)});
}
function stResult(verified) {
  return stAction('/result', {
    verified, observed_positive: $('#stPositive').checked, observed_negative: $('#stNegative').checked,
    correct_joint: $('#stCorrect').checked, note: $('#stNote').value
  });
}
function stConfigureADC() {
  const data = {verified_with_multimeter: $('#stADCVerified').checked};
  for (const label of ['ctrl', 'load']) {
    const id = '#stADC' + label;
    data[label] = {
      channel: +$(id + 'Channel').value, full_scale_v: +$(id + 'Scale').value, offset_v: +$(id + 'Offset').value,
      minimum_v: +$(id + 'Min').value, maximum_v: +$(id + 'Max').value, max_drop_v: +$(id + 'Drop').value
    };
  }
  stAction('/adc', data);
}
async function stDownload() {
  try {
    const response = await fetch('/api/servo-tests/results', {headers: stHeaders()});
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail);
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], {type: 'application/json'}));
    const link = document.createElement('a');
    link.href = url;
    link.download = 'servo-test-results.json';
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (error) { setText($('#stError'), error.message); }
}

function stPreparationHint(state, servo, fresh, checklist) {
  if (!fresh) return 'Esperando telemetría reciente.';
  if (state.controller_busy || stRequests) return 'El controlador está procesando una orden.';
  if (!window.controlToken || !$('#stKey').value) return 'Introduce la clave local y pulsa Tomar control.';
  if (state.output_may_hold) return 'Retira la señal antes de preparar otra prueba.';
  if (state.state === 'FAULT' || state.state === 'EMERGENCY_STOP') return 'Revisa el fallo y reinicia desde Registro y recuperación.';
  if (state.state === 'READY_FOR_CALIBRATION') return 'Referencia preparada. Continúa en Probar movimiento.';
  if (!servo) return 'Elige un servo.';
  if (!servo.mapping_checked || !servo.reference_checked) return 'Abre Configurar este canal y guarda el cableado y la referencia comprobados.';
  if (!(checklist.servo_supply_v >= 4.8 && checklist.servo_supply_v <= 6)) return 'Introduce la tensión medida en la salida del servo (4,8–6,0 V).';
  const remaining = Object.keys(stChecks).filter(key => !checklist[key]).length;
  if (remaining) return 'Comprobaciones físicas pendientes: ' + remaining + '.';
  if (servo.leg === null && !checklist.head_cable_slack) return 'Confirma la holgura de los cables de la cabeza.';
  const earlier = state.servos.some(other => other.leg !== null && (servo.leg === null || other.leg < servo.leg) && other.physical_status !== 'VERIFICADO');
  if (earlier && !checklist.head_out_of_order_authorized && !checklist.channel_12_diagnostic) {
    if (stIsChannel12(servo)) return 'Marca la autorización del canal 12 para probarlo fuera de orden.';
    if (servo.leg === null) return 'Verifica las patas o autoriza explícitamente la prueba anticipada de cabeza.';
    return 'El controlador requiere verificar primero las patas anteriores.';
  }
  return '';
}
function stButtons() {
  const state = stSnapshot;
  if (!state) return;
  const servo = stCurrent();
  const fresh = performance.now() - stReceived < 1200;
  const access = Boolean(fresh && window.controlToken && $('#stKey').value && !state.controller_busy && !stRequests);
  const selected = Boolean(servo && servo.name === state.selected);
  const prepared = state.state === 'READY_FOR_CALIBRATION';
  const canMove = access && selected && state.state === 'CALIBRATING' && !state.moving && !state.abort_requested && state.commanded_angle !== null;
  const step = Number($('#stStep').value);
  const validStep = step > 0 && step <= 2;
  const hint = stPreparationHint(state, servo, fresh, stChecklist());
  $('#stPrepareButton').disabled = Boolean(hint);
  setText($('#stPrepareHint'), hint || 'Preparar comprueba el canal sin enviar PWM.');
  $('#stServo').disabled = Boolean(prepared || state.output_may_hold || stRequests);
  $('#stSave').disabled = !access || prepared || state.output_may_hold || !servo;
  $('#stActivate').disabled = !(access && selected && prepared && stNonce && $('#stAuthorize').checked);
  $('#stPlus').disabled = !(canMove && validStep && state.commanded_angle + step <= servo.maximum);
  $('#stMinus').disabled = !(canMove && validStep && state.commanded_angle - step >= servo.minimum);
  const mayRecord = access && selected && state.commanded_angle !== null && !state.moving && $('#stNote').value.trim();
  $('#stVerified').disabled = !(mayRecord && $('#stPositive').checked && $('#stNegative').checked && $('#stCorrect').checked);
  $('#stFailed').disabled = !mayRecord;
  $('#stDisable').disabled = !(access && state.output_may_hold && $('#stSecured').checked);
  let moveHint = 'Aplica primero la referencia para habilitar los pasos.';
  if (selected && state.output_may_hold) {
    moveHint = 'Objetivo comandado ' + (state.target_angle ?? '—') + '° · límites ' + servo.minimum + '° a ' + servo.maximum + '° · posición física sin medir.';
  }
  setText($('#stMoveHint'), moveHint);
}
function stChannelSummary() {
  const servo = stCurrent();
  if (!servo) return;
  $('#stHeadChecks').hidden = servo.leg !== null;
  $('#stChannel12Option').hidden = !stIsChannel12(servo);
  const calibration = servo.calibration === 'PENDING' ? 'pendiente' : servo.calibration.toLowerCase();
  setText($('#stChannelInfo'), 'PCA 0x' + servo.address.toString(16) + ' · canal ' + servo.channel + ' · calibración ' + calibration + ' · ' + servo.connector);
}
function stRender(state) {
  const picker = $('#stServo');
  const layout = state.servos.map(v => v.name).join('|');
  const rebuild = layout !== stLayout;
  if (rebuild) {
    const previous = picker.value;
    stLayout = layout;
    picker.replaceChildren();
    stOptions.clear();
    for (const servo of state.servos) {
      const option = document.createElement('option');
      option.value = servo.name;
      picker.add(option);
      stOptions.set(servo.name, option);
    }
    if (stOptions.has(previous)) picker.value = previous;
  }
  for (const servo of state.servos) {
    setText(stOptions.get(servo.name), stLabel(servo) + ' · canal ' + servo.channel + ' · ' + servo.physical_status.toLowerCase());
  }
  const active = state.servos.find(v => v.name === state.selected);
  const followActive = active && (state.output_may_hold || state.state === 'READY_FOR_CALIBRATION') && picker.value !== active.name;
  if (followActive) picker.value = active.name;
  if (rebuild || followActive) stSelectChannel();
  stChannelSummary();
  setText($('#stState'), (stStateNames[state.state] || state.state) + ' · ' + state.verified + '/' + state.servos.length + ' verificados · ' +
    (state.output_may_hold ? 'PWM activo o incierto' : 'Salidas deshabilitadas'));
  if (state.error) setText($('#stError'), state.error);
  const p = state.power;
  let power = 'Diagnóstico eléctrico pendiente.';
  if (p) {
    const flags = p.throttled == null ? 'desconocido' : '0x' + p.throttled.toString(16);
    power = 'Throttled ' + flags + ' · CTRL ' + (p.voltage?.ctrl?.toFixed(2) ?? '—') + ' V · LOAD ' + (p.voltage?.load?.toFixed(2) ?? '—') + ' V';
    if (p.minimum_v) power += ' · mínimos ' + JSON.stringify(p.minimum_v);
    if (p.error) power += ' · ' + p.error;
  }
  setText($('#stPower'), power);
  const devices = state.diagnostics?.devices;
  setText($('#stBus'), state.diagnostics?.error || ['0x40','0x41'].map(addr => 'PCA ' + addr + ' ' + (devices?.[addr]?.responded ? 'responde' : 'sin confirmar')).join(' · '));
  setText($('#stReferenceSummary'), active ? stLabel(active) + ' · referencia ' + (active.reference_angle ?? '—') + '° / ' +
    (state.reference_pulse_us ?? active.reference_us ?? '—') + ' µs · canal ' + active.channel : 'Ningún canal preparado.');
  stButtons();
}
window.renderServoTests = function(state) {
  stSnapshot = state;
  stReceived = performance.now();
  if (state.state !== 'READY_FOR_CALIBRATION') stNonce = null;
  window.servoTestActive = state.output_may_hold || state.state === 'READY_FOR_CALIBRATION';
  if (!$('#servos').hidden) stRender(state);
};
window.addEventListener('hexavision:view', () => {
  if (!$('#servos').hidden && stSnapshot) stRender(stSnapshot);
});
$('#servoTestCenter').addEventListener('input', stButtons);
setInterval(() => { if (!$('#servos').hidden) stButtons(); }, 300);
window.addEventListener('blur', () => { if (window.controlToken && window.servoTestActive) stAction('/stop'); });
