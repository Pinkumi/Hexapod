/* Controles del panel existente; una conexión de telemetría, detecciones sin persistencia. */
const $ = selector => document.querySelector(selector);
let latestVision = null, receivedAt = 0, socket;
let lastFrameSize = '', imageRetryAt = 0;
async function request(url, body) {
  const options = body === undefined ? {} : {method:'POST', headers:{'Content-Type':'application/json', ...(window.controlToken?{'X-Control-Token':window.controlToken}:{})}, body:JSON.stringify(body)};
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : data.detail?.error || `HTTP ${response.status}`);
  return data;
}
async function action(task) {
  try { return await task(); } catch (e) { $('#connection').textContent = e.message; }
}
async function post(url, body={}) { await action(async()=>{await request(url, body); await refresh();}); }
function mode(mode) { post('/api/robot/mode', {mode}); }
function cmd(direction) { if(direction==='stop')post('/api/robot/halt'); else post('/api/robot/command', {direction,speed:$('#speed')?+$('#speed').value/100:.1}); }
async function refresh() { render(await request('/api/robot/state')); }
function render(s) {
  $('#state').textContent = `${s.mode} · ${s.armed?'ARMADO':'DESARMADO'}`;
  if (s.camera) renderCamera(s.camera);
  if (s.vision) updateVision(s.vision);
  if (s.hands) updateHands(s.hands);
  if (window.renderRobot) window.renderRobot(s);
  if (window.renderServoTests && s.servo_tests) window.renderServoTests(s.servo_tests);
}
function renderCamera(s) {
  const img = $('#liveImage');
  $('#camfps').textContent = `${s.available?s.fps:0} FPS · ${(s.frame_size||s.resolution).join('×')}`;
  $('#cammsg').textContent = s.error || (s.available ? 'CSI real · ver estado en Servo Test Center' : 'Cámara apagada');
  if (s.available) {
    img.hidden = false;
    if (!img.getAttribute('src') && Date.now() >= imageRetryAt) img.src = `/stream.mjpg?t=${Date.now()}`;
  } else {
    img.removeAttribute('src'); img.hidden = true; clearDetections();
  }
}
$('#liveImage').onerror = () => { $('#liveImage').removeAttribute('src'); imageRetryAt=Date.now()+2000; clearDetections(); };
$('#liveImage').onload = () => drawDetections(latestVision);
function cameraOn() { action(async()=>{const s=await request('/api/camera/start',{});renderCamera(s);}); }
function cameraOff() { action(async()=>{renderCamera(await request('/api/camera/stop',{}));updateVision(await request('/api/vision/status'));}); }
function cameraSettings() { action(async()=>{
  const [width,height]=$('#res').value.split(',').map(Number);
  $('#liveImage').removeAttribute('src');clearDetections();
  renderCamera(await request('/api/camera/settings',{width,height,quality:+$('#quality').value,rotation:0}));
}); }
function toggleVision() { action(async()=>updateVision(await request(latestVision?.enabled?'/api/vision/stop':'/api/vision/start',{}))); }
function visionSettings() { action(async()=>updateVision(await request('/api/vision/settings',{
  profile:$('#profile').value,confidence:+$('#confidence').value/100,
  classes:[...document.querySelectorAll('.class-filter:checked')].map(x=>x.value)
}))); }
function selectTarget(cls,x,y) { action(async()=>updateVision(await request('/api/vision/track',{target_class:cls,center:{x,y}}))); }
function stopTracking() { action(async()=>updateVision(await request('/api/vision/track/stop',{}))); }
function updateVision(v) {
  latestVision=v;receivedAt=performance.now();
  $('#visionToggle').textContent=v.enabled?'Desactivar IA':'Activar IA';
  const m=v.metrics||{};
  $('#visionStats').textContent=v.error || `${v.loading?'Cargando modelo':v.enabled?'IA activa':'IA apagada'} · ${v.people_count} personas · ${v.fps} FPS IA · ${v.latency_ms??'—'} ms · CPU ${m.cpu_percent??'—'}% · RAM ${m.memory_mb??'—'} MB · ${m.temperature_c?.toFixed(1)??'—'} °C`;
  const list=$('#visionObjects');list.replaceChildren();
  for (const d of v.detections||[]) {
    const b=document.createElement('button');b.textContent=`Seguir ${d.class} (${Math.round(d.confidence*100)}%)`;
    b.onclick=()=>selectTarget(d.class,d.center.x,d.center.y);list.appendChild(b);
  }
  const h=v.head_target;
  $('#headTrack').textContent=h?.enabled?`${h.state} · pan ${h.pan_deg}° / tilt ${h.tilt_deg}° · SIMULADO`:'Seguimiento apagado · cuello simulado';
  drawDetections(v);
}
function clearDetections() {
  const c=$('#detectionCanvas');c.getContext('2d').clearRect(0,0,c.width,c.height);
}
function drawDetections(v) {
  const canvas=$('#detectionCanvas'),img=$('#liveImage');clearDetections();
  if (!v?.enabled || !$('#showDetections').checked || img.hidden || !img.naturalWidth) return;
  if (v.age_seconds===null || v.age_seconds+(performance.now()-receivedAt)/1000>=2) return;
  if (!v.frame_size || v.frame_size[0]!==img.naturalWidth || v.frame_size[1]!==img.naturalHeight) return;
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
  socket.onopen=()=>{$('#connection').textContent='Conectado · procesamiento local';};
  socket.onmessage=e=>render(JSON.parse(e.data));
  socket.onclose=()=>{clearHands();clearDetections();$('#visionObjects').replaceChildren();$('#connection').textContent='Sin conexión · reconectando…';setTimeout(connect,2000);};
  socket.onerror=()=>socket.close();
}
setInterval(()=>{
  drawDetections(latestVision);
  if (latestVision && (latestVision.age_seconds??3)+(performance.now()-receivedAt)/1000>=2) $('#visionObjects').replaceChildren();
},250);
window.addEventListener('resize',()=>drawDetections(latestVision));
window.addEventListener('blur',()=>{if(latestVision)clearDetections();});
action(refresh);connect();

let latestHands=null, handsReceived=0;
const handEdges=[[0,1],[1,2],[2,3],[3,4],[0,5],[5,6],[6,7],[7,8],[5,9],[9,10],[10,11],[11,12],[9,13],[13,14],[14,15],[15,16],[13,17],[0,17],[17,18],[18,19],[19,20]];
function toggleHands(){action(async()=>updateHands(await request(latestHands?.enabled?'/api/hands/stop':'/api/hands/start',{})));}
function clearHands(){const c=$('#handCanvas');c.getContext('2d').clearRect(0,0,c.width,c.height);}
function updateHands(h){
  latestHands=h;handsReceived=performance.now();
  $('#handsToggle').textContent=h.enabled?'Desactivar manos':'Activar manos';
  $('#handsStatus').textContent=h.error||(h.loading?'Cargando MediaPipe…':!h.enabled?'Manos apagadas':
    `${h.fps} FPS manos · ${h.latency_ms??'—'} ms · `+(h.hands.length?(h.hands[0].palm_front&&h.hands[0].open?'Palma frontal estimada · mueve a izquierda y derecha':'Mano visible · abre la palma hacia la cámara'):'No se ve una mano'));
  $('#waveStatus').textContent=h.event?.message||'';drawHands();
}
function drawHands(){
  clearHands();const h=latestHands,img=$('#liveImage'),canvas=$('#handCanvas');
  if(!h?.enabled||h.age_seconds===null||h.age_seconds+(performance.now()-handsReceived)/1000>=.8||img.hidden||!img.naturalWidth)return;
  if(!$('#showHands').checked||!h.frame_size||h.frame_size[0]!==img.naturalWidth||h.frame_size[1]!==img.naturalHeight)return;
  canvas.width=img.naturalWidth;canvas.height=img.naturalHeight;const c=canvas.getContext('2d');c.lineWidth=2;
  for(const hand of h.hands){
    const pts=hand.points.map(p=>({x:p.x*canvas.width,y:p.y*canvas.height}));
    c.strokeStyle=hand.palm_front&&hand.open?'#61efa0':'#ffc760';
    for(const [a,b] of handEdges){c.beginPath();c.moveTo(pts[a].x,pts[a].y);c.lineTo(pts[b].x,pts[b].y);c.stroke();}
    c.fillStyle='#fff';for(const p of pts){c.beginPath();c.arc(p.x,p.y,3,0,2*Math.PI);c.fill();}
  }
}
setInterval(()=>{drawHands();if(performance.now()-handsReceived>1000)$('#waveStatus').textContent='';},200);
