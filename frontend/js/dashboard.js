/* Controles del panel existente; una conexión de telemetría, detecciones sin persistencia. */
let latestVision = null, receivedAt = 0, socket;
let currentCamera = null, imageRetryAt = 0, cameraBusy = false;
let lastSettings = '', lastVisionSettings = '';
async function request(url, body) {
  const options = body === undefined ? {} : {method:'POST', headers:{'Content-Type':'application/json', ...(window.controlToken?{'X-Control-Token':window.controlToken}:{})}, body:JSON.stringify(body)};
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : data.detail?.error || `HTTP ${response.status}`);
  return data;
}
async function action(task) {
  try { dismissError(); return await task(); } catch (e) { showError(e.message); }
}
async function post(url, body={}) { await action(async()=>{await request(url, body); await refresh();}); }
async function refresh() { render(await request('/api/robot/state')); }
const stateNames = {DESARMADO: 'Desarmado', INACTIVO: 'Inactivo', MANUAL: 'Manual', SIGUIENDO: 'Siguiendo',
  PAUSADO_PALMA: 'Pausado (palma)', EVITANDO: 'Evitando', ACCION: 'Acción', BLOQUEADO: 'Bloqueado'};
function render(s) {
  const tests = s.servo_tests, m = s.motion;
  if (m) {
    setText($('#systemArmed'), m.emergency ? 'Emergencia' : stateNames[m.state] || m.state);
    setText($('#systemMode'), m.mode === 'FISICO' ? 'Físico' : 'Simulación');
  }
  if (tests) {
    setText($('#systemPwm'), tests.output_may_hold ? 'Activa o incierta' : 'Deshabilitada');
    setText($('#systemCount'), tests.verified + ' / ' + tests.servos.length);
    $('#systemProgress').max = tests.servos.length || 1;
    $('#systemProgress').value = tests.verified;
    window.servoTestActive = tests.output_may_hold || tests.state === 'READY_FOR_CALIBRATION';
    $('#activeTest').hidden = !window.servoTestActive;
    if (window.servoTestActive) {
      const status = tests.output_may_hold ? 'PWM activo o incierto' : 'Referencia preparada';
      setText($('#activeTestText'), status + ' · ' + (tests.selected || 'servo individual'));
    }
    window.renderServoTests(tests);
  }
  if (s.camera) renderCamera(s.camera);
  if (s.vision) updateVision(s.vision);
  if (s.hands) updateHands(s.hands);
  if (m) window.renderMotion(m, s);
}

function renderCamera(s) {
  currentCamera = s;
  const img = $('#liveImage');
  const size = s.frame_size || s.resolution;
  const visible = s.available && !$('#panel').hidden;
  const failed = Boolean(s.error);
  setText($('#camfps'), size.join(' × ') + '  /  ' + (s.available ? s.fps : 0) + ' FPS');
  setText($('#cammsg'), s.error || 'Cámara en reposo');
  setText($('#cameraState'), failed ? 'Error' : s.available ? 'En vivo' : 'Apagada');
  $('#cameraBadge').dataset.state = failed ? 'error' : s.available ? 'live' : 'off';
  $('#cameraStart').hidden = s.available;
  $('#cameraStart').disabled = cameraBusy;
  $('#cameraStop').hidden = !s.available;
  $('#cameraStop').disabled = cameraBusy;
  $('#liveFrame').hidden = !visible;
  $('#cameraEmpty').hidden = visible;
  const settings = s.resolution.join(',') + '/' + s.quality;
  if (lastSettings !== settings) {
    lastSettings = settings;
    $('#res').value = s.resolution.join(',');
    $('#quality').value = s.quality;
    $('#jpegValue').value = s.quality;
  }
  if (visible) {
    img.hidden = false;
    if (!img.getAttribute('src') && Date.now() >= imageRetryAt) img.src = '/stream.mjpg?t=' + Date.now();
  } else if (!img.hidden || img.hasAttribute('src')) {
    img.removeAttribute('src');
    img.hidden = true;
    clearDetections();
    clearHands();
  }
}
$('#liveImage').onerror = () => {
  if (!$('#liveImage').hasAttribute('src')) return;
  imageRetryAt = Date.now() + 2000;
  $('#liveImage').removeAttribute('src');
  clearDetections();
  clearHands();
};
$('#liveImage').onload = () => { drawDetections(latestVision); drawHands(); };
window.addEventListener('hexavision:view', () => {
  if (currentCamera) renderCamera(currentCamera);
});
async function cameraCommand(path, body = {}) {
  if (cameraBusy) return;
  cameraBusy = true;
  $('#cameraStart').disabled = $('#cameraStop').disabled = true;
  try {
    await action(async () => renderCamera(await request('/api/camera/' + path, body)));
  } finally {
    cameraBusy = false;
    if (currentCamera) renderCamera(currentCamera);
  }
}
function cameraOn() { return cameraCommand('start'); }
function cameraOff() { return cameraCommand('stop'); }
function cameraSettings() {
  const [width, height] = $('#res').value.split(',').map(Number);
  return cameraCommand('settings', {width, height, quality: Number($('#quality').value), rotation: 0});
}
function toggleVision() { action(async()=>updateVision(await request(latestVision?.enabled?'/api/vision/stop':'/api/vision/start',{}))); }
function visionSettings() { action(async()=>updateVision(await request('/api/vision/settings',{
  profile:$('#profile').value,confidence:+$('#confidence').value/100,
  classes:[...document.querySelectorAll('.class-filter:checked')].map(x=>x.value)
}))); }
function selectTarget(cls,x,y) { action(async()=>updateVision(await request('/api/vision/track',{target_class:cls,center:{x,y}}))); }
function stopTracking() { action(async()=>updateVision(await request('/api/vision/track/stop',{}))); }
function updateVision(v) {
  latestVision=v;receivedAt=performance.now();
  setText($('#visionToggle'), v.enabled ? 'Desactivar IA' : 'Activar IA');
  $('#visionToggle').disabled = !v.enabled && !currentCamera?.available;
  $('#visionToggle').title = $('#visionToggle').disabled ? 'Enciende primero la cámara' : '';
  setText($('#systemVision'), v.error ? 'Error' : v.loading ? 'Cargando' : v.enabled ? 'Activa' : 'Inactiva');
  const settings = JSON.stringify([v.profile, v.confidence, v.classes]);
  if (settings !== lastVisionSettings) {
    lastVisionSettings = settings;
    $('#profile').value = v.profile;
    $('#confidence').value = Math.round(v.confidence * 100);
    setText($('#confidenceText'), $('#confidence').value + '%');
    document.querySelectorAll('.class-filter').forEach(box => { box.checked = v.classes.includes(box.value); });
  }
  const m=v.metrics||{};
  setText($('#visionStats'), v.error || (!v.enabled ? (currentCamera?.available ? 'Detección en reposo.' : 'Enciende la cámara para detectar objetos.') : `${v.loading?'Cargando modelo':v.enabled?'IA activa':'IA apagada'} · ${v.people_count} personas · ${v.fps} FPS IA · ${v.latency_ms??'—'} ms · CPU ${m.cpu_percent??'—'}% · RAM ${m.memory_mb??'—'} MB · ${m.temperature_c?.toFixed(1)??'—'} °C`));
  const list=$('#visionObjects');list.replaceChildren();
  for (const d of v.detections||[]) {
    const b=document.createElement('button');b.textContent=`Seguir ${d.class} (${Math.round(d.confidence*100)}%)`;
    b.onclick=()=>selectTarget(d.class,d.center.x,d.center.y);list.appendChild(b);
  }
  const h=v.head_target;
  $('#headTrack').textContent=h?.enabled?`${h.state} · pan ${h.pan_deg}° / tilt ${h.tilt_deg}° · SIMULADO`:'Seguimiento apagado · cuello simulado';
  drawDetections(v);
}
let detectionDrawn = false;
function clearDetections() {
  if (!detectionDrawn) return;
  const c = $('#detectionCanvas');
  c.getContext('2d').clearRect(0, 0, c.width, c.height);
  detectionDrawn = false;
}
function drawDetections(v) {
  const canvas=$('#detectionCanvas'),img=$('#liveImage');clearDetections();
  if (!v?.enabled || !$('#showDetections').checked || img.hidden || !img.naturalWidth) return;
  if (v.age_seconds===null || v.age_seconds+(performance.now()-receivedAt)/1000>=2) return;
  if (!v.frame_size || v.frame_size[0]!==img.naturalWidth || v.frame_size[1]!==img.naturalHeight) return;
  if (!v.detections.length) return;
  detectionDrawn = true;
  canvas.width=img.naturalWidth;canvas.height=img.naturalHeight;
  const c=canvas.getContext('2d');c.lineWidth=2;c.font='16px system-ui';
  for(const d of v.detections||[]) {
    const b=d.box,label=`${d.class} ${Math.round(d.confidence*100)}%`;
    c.strokeStyle='#39d9e7';c.fillStyle='#39d9e7';c.strokeRect(b.x,b.y,b.width,b.height);
    const y=Math.max(20,b.y);c.fillRect(b.x,y-20,c.measureText(label).width+10,20);
    c.fillStyle='#071117';c.fillText(label,b.x+5,y-4);
  }
}
function connect() {
  socket=new WebSocket(`${location.protocol==='https:'?'wss':'ws'}://${location.host}/ws/telemetry`);
  socket.onopen = () => {
    $('#connection').parentElement.dataset.link = 'online';
    setText($('#connection'), 'En línea');
  };
  socket.onmessage = e => render(JSON.parse(e.data));
  socket.onclose = () => {
    clearHands();
    clearDetections();
    $('#visionObjects').replaceChildren();
    $('#connection').parentElement.dataset.link = 'offline';
    setText($('#connection'), 'Sin conexión');
    setTimeout(connect, 2000);
  };
  socket.onerror=()=>socket.close();
}
setInterval(()=>{
  drawDetections(latestVision);
  if (latestVision && (latestVision.age_seconds??3)+(performance.now()-receivedAt)/1000>=2) $('#visionObjects').replaceChildren();
},250);
window.addEventListener('resize',()=>drawDetections(latestVision));
window.addEventListener('blur',()=>{if(latestVision)clearDetections();});
document.addEventListener('DOMContentLoaded', () => { action(refresh); connect(); });

let latestHands=null, handsReceived=0;
const GESTURE_NAMES={PALMA:'✋ Palma',OK:'👌 OK',VICTORIA:'✌️ Victoria',DERECHA:'👉 Derecha',IZQUIERDA:'👈 Izquierda',ABAJO:'👇 Abajo',ARRIBA:'☝️ Arriba'};
const handEdges=[[0,1],[1,2],[2,3],[3,4],[0,5],[5,6],[6,7],[7,8],[5,9],[9,10],[10,11],[11,12],[9,13],[13,14],[14,15],[15,16],[13,17],[0,17],[17,18],[18,19],[19,20]];
function toggleHands(){action(async()=>updateHands(await request(latestHands?.enabled?'/api/hands/stop':'/api/hands/start',{})));}
let handsDrawn = false;
function clearHands() {
  if (!handsDrawn) return;
  const c = $('#handCanvas');
  c.getContext('2d').clearRect(0, 0, c.width, c.height);
  handsDrawn = false;
}
function updateHands(h){
  latestHands=h;handsReceived=performance.now();
  setText($('#handsToggle'), h.enabled ? 'Desactivar manos' : 'Activar manos');
  $('#handsToggle').disabled = !h.enabled && !currentCamera?.available;
  $('#handsToggle').title = $('#handsToggle').disabled ? 'Enciende primero la cámara' : '';
  $('#handsStatus').textContent=h.error||(h.loading?'Cargando MediaPipe…':!h.enabled?(currentCamera?.available?'Detección en reposo.':'Enciende la cámara para reconocer una mano.'):
    `${h.fps} FPS manos · ${h.latency_ms??'—'} ms · `+(h.hands.length?(h.hands[0].gesture?'Gesto: '+(GESTURE_NAMES[h.hands[0].gesture]||h.hands[0].gesture):h.hands[0].palm_front&&h.hands[0].open?'Palma frontal estimada':'Mano visible sin gesto'):'No se ve una mano'));
  $('#waveStatus').textContent=h.event?.message||'';drawHands();
}
function drawHands(){
  clearHands();const h=latestHands,img=$('#liveImage'),canvas=$('#handCanvas');
  if(!h?.enabled||h.age_seconds===null||h.age_seconds+(performance.now()-handsReceived)/1000>=.8||img.hidden||!img.naturalWidth)return;
  if(!$('#showHands').checked||!h.frame_size||h.frame_size[0]!==img.naturalWidth||h.frame_size[1]!==img.naturalHeight)return;
  if (!h.hands.length) return;
  handsDrawn = true;
  canvas.width=img.naturalWidth;canvas.height=img.naturalHeight;const c=canvas.getContext('2d');c.lineWidth=2;
  for(const hand of h.hands){
    const pts=hand.points.map(p=>({x:p.x*canvas.width,y:p.y*canvas.height}));
    c.strokeStyle=hand.palm_front&&hand.open?'#61efa0':'#ffc760';
    for(const [a,b] of handEdges){c.beginPath();c.moveTo(pts[a].x,pts[a].y);c.lineTo(pts[b].x,pts[b].y);c.stroke();}
    c.fillStyle='#fff';for(const p of pts){c.beginPath();c.arc(p.x,p.y,3,0,2*Math.PI);c.fill();}
    if(hand.gesture){const label=GESTURE_NAMES[hand.gesture]||hand.gesture;c.font='bold 18px system-ui';const w=c.measureText(label).width+16;
      c.fillStyle='#ffd23f';c.strokeStyle='#0d0f1a';c.lineWidth=3;c.fillRect(pts[0].x-w/2,pts[0].y+10,w,28);c.strokeRect(pts[0].x-w/2,pts[0].y+10,w,28);
      c.fillStyle='#0d0f1a';c.textAlign='center';c.fillText(label,pts[0].x,pts[0].y+30);c.textAlign='left';c.lineWidth=2;}
  }
}
setInterval(()=>{drawHands();if(performance.now()-handsReceived>1000)$('#waveStatus').textContent='';},200);
