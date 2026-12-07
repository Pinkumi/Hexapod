/* Controles de commissioning: ningún botón habilita salidas físicas. */
window.controlToken=null;
let robotSnapshot=null, heldDirection=null, renewalBusy=false, commandBusy=false;
function takeControl(){action(async()=>{const r=await request('/api/control/claim',{token:window.controlToken});window.controlToken=r.token;await refresh();});}
setInterval(async()=>{
  if(!window.controlToken||document.hidden||renewalBusy)return;
  renewalBusy=true;
  try{const r=await request('/api/control/claim',{token:window.controlToken});window.controlToken=r.token;}
  catch(e){window.controlToken=null;heldDirection=null;$('#controlState').textContent=e.message;}
  finally{renewalBusy=false;}
},700);
function releaseMotion(){
  const wasMoving = heldDirection !== null;
  heldDirection = null;
  if (wasMoving && window.controlToken) post('/api/robot/halt');
}
setInterval(async()=>{
  if(!heldDirection||!window.controlToken||commandBusy)return;
  commandBusy=true;
  try{await request('/api/robot/command',{direction:heldDirection,speed:+$('#speed').value/100});}
  catch(e){heldDirection=null;$('#controlState').textContent=e.message;}
  finally{commandBusy=false;}
},200);
const keys={w:'forward',s:'back',a:'turn_left',d:'turn_right'};
window.addEventListener('keydown',e=>{
  if ($('#simulador').hidden || /^(INPUT|SELECT|TEXTAREA|BUTTON|SUMMARY|A)$/.test(e.target.tagName) || window.servoTestActive) return;
  if(keys[e.key.toLowerCase()]){e.preventDefault();heldDirection=keys[e.key.toLowerCase()];}
  if(e.code==='Space'){e.preventDefault();heldDirection=null;if(window.controlToken)post('/api/robot/halt');}
});
window.addEventListener('keyup',e=>{if(keys[e.key.toLowerCase()])releaseMotion();});
window.addEventListener('blur',releaseMotion);
window.addEventListener('hexavision:view', () => {
  if ($('#simulador').hidden) releaseMotion();
  else if (robotSnapshot) window.renderRobot(robotSnapshot);
});
document.addEventListener('visibilitychange',()=>{if(document.hidden)releaseMotion();});
const joystick=$('#joystick');
function drag(e){
  if(!joystick.hasPointerCapture(e.pointerId))return;
  const r=joystick.getBoundingClientRect(),x=e.clientX-r.left-r.width/2,y=e.clientY-r.top-r.height/2;
  if(Math.hypot(x,y)<15){heldDirection=null;return;}
  heldDirection=Math.abs(x)>Math.abs(y)?(x<0?'turn_left':'turn_right'):(y<0?'forward':'back');
}
joystick.onpointerdown=e=>{joystick.setPointerCapture(e.pointerId);drag(e);};
joystick.onpointermove=drag;joystick.onpointerup=releaseMotion;joystick.onpointercancel=releaseMotion;joystick.onlostpointercapture=releaseMotion;
function currentServo(){return robotSnapshot?.calibration?.servos.find(s=>s.name===$('#servoSelect').value);}
function loadServoForm(){
  const s=currentServo();if(!s)return;
  for(const [id,key] of Object.entries({calNeutral:'neutral',calMin:'minimum',calMax:'maximum',calOffset:'offset',calVelocity:'max_velocity',calAcceleration:'max_acceleration',calPulseMin:'pulse_min',calPulseMax:'pulse_max'}))$('#'+id).value=s[key];
  $('#calInvert').checked=s.inverted;$('#calIdentified').checked=s.identified;$('#calDone').checked=s.calibrated;
}
function saveServo(){post('/api/calibration/'+$('#servoSelect').value,{
  neutral:+$('#calNeutral').value,minimum:+$('#calMin').value,maximum:+$('#calMax').value,offset:+$('#calOffset').value,
  inverted:$('#calInvert').checked,identified:$('#calIdentified').checked,calibrated:$('#calDone').checked,
  max_velocity:+$('#calVelocity').value,max_acceleration:+$('#calAcceleration').value,
  pulse_min:+$('#calPulseMin').value,pulse_max:+$('#calPulseMax').value
});}
function servoStep(delta){post('/api/calibration/'+$('#servoSelect').value+'/step',{delta});}
function recordNeutral(){const s=currentServo();if(s?.last_commanded!=null){$('#calNeutral').value=s.last_commanded;saveServo();}}
function centerHead(){const c=robotSnapshot?.calibration?.servos;if(c)post('/api/head',{pan:c.find(s=>s.name==='head_pan').neutral,tilt:c.find(s=>s.name==='head_tilt').neutral});}
function saveMotion(){post('/api/motion/settings',{gait:$('#gait').value,height:+$('#height').value,step:+$('#stepLength').value,lift:+$('#lift').value,frequency:+$('#frequency').value});}
function setScenario(enabled){post('/api/simulation/sensors',{enabled,distance_cm:$('#simUnknown').checked?null:+$('#simDistance').value,roll:+$('#simRoll').value,pitch:0,battery_fault:$('#simBattery').checked});}
function setLEDs(){const h=$('#ledColor').value;post('/api/leds',{rgb:[1,3,5].map(i=>parseInt(h.slice(i,i+2),16)),brightness:+$('#ledBrightness').value/100});}
window.renderRobot=function(s){
  robotSnapshot=s;
  if ($('#simulador').hidden) return;
  $('#hardwareLock').textContent=s.servo_tests?.output_may_hold?'Hay una señal física activa o incierta. Revisa el banco de servos.':'La marcha de esta sección controla el modelo virtual.';
  $('#controlState').textContent=`${window.controlToken?'Este navegador tiene una sesión':'Sin sesión propia'} · propietario ${s.controller.owned?'activo':'ninguno'} · jitter ${s.controller.jitter_ms} ms · ${s.fault||'sin fallo'}`;
  $('#gestureState').textContent=`Gesto confirmado: ${s.gesture||'ninguno'} · modo ${s.mode}`;
  const cal=s.calibration,select=$('#servoSelect');
  if(!select.options.length){for(const v of cal.servos){const o=document.createElement('option');o.value=v.name;o.textContent=v.name+' · canal '+v.logical;select.add(o);}loadServoForm();}
  const selected=currentServo();
  $('#servoInfo').textContent=selected?`${selected.name} · I²C ${selected.address} / canal ${selected.channel} · comandado ${selected.last_commanded?.toFixed(1)??'—'}° · posición física desconocida`:'';
  $('#calibrationState').textContent=cal.error||`${cal.servos.filter(v=>v.calibrated).length}/20 calibrados en simulación · físico sin verificar`;
  const sens=s.sensors,u=sens.ultrasonic,imu=sens.imu;
  $('#sensorState').textContent=`${sens.source} · distancia ${u?.cm??'desconocida'} cm · roll ${imu?.roll??'—'}° / pitch ${imu?.pitch??'—'}° · voltajes sin medición · ${s.radar.state}`;
  $('#ledState').textContent=`${s.leds.hardware} · ${s.leds.effect} · brillo ${Math.round(s.leds.brightness*100)}%`;
  $('#robotEvents').textContent=s.events.map(e=>e.message).join('\n');
  document.querySelectorAll('.leg').forEach((el,i)=>{el.textContent='Pata '+(i+1)+' · '+cal.servos.filter(v=>v.leg===i+1).map(v=>v.last_commanded==null?'—':v.last_commanded.toFixed(1)+'°').join(' / ');});
  drawRobot(s);drawRadar(s.radar);
};
function drawRobot(s){
  const c=$('#robotCanvas').getContext('2d');c.clearRect(0,0,420,280);c.strokeStyle='#39d9e7';c.fillStyle='#172f3c';
  c.beginPath();c.ellipse(210,140,45,65,0,0,Math.PI*2);c.fill();c.stroke();
  s.motion.feet.forEach(([x,y,z],i)=>{const px=210+x*.45,py=140-y*.45;c.beginPath();c.moveTo(210+x*.12,140-y*.12);c.lineTo(px,py);c.stroke();c.fillStyle='#eaf6f7';c.fillText(String(i+1),px,py);});
  c.fillText('FRENTE ↑ · SIMULADO',140,15);
}
function drawRadar(r){
  const c=$('#radarCanvas').getContext('2d');c.clearRect(0,0,420,240);c.strokeStyle='#344956';
  for(const radius of [50,100,150,200]){c.beginPath();c.arc(210,220,radius,Math.PI,2*Math.PI);c.stroke();}
  c.fillStyle='#8ea3b1';c.fillText('Sin marcas = desconocido',10,15);
  for(const s of r.sectors){const a=s.pan*Math.PI/180,d=Math.min(s.cm,200);c.fillStyle=s.cm<=r.stop_cm?'#ff6363':'#39d9e7';c.beginPath();c.arc(210+Math.sin(a)*d,220-Math.cos(a)*d,5,0,Math.PI*2);c.fill();}
}
