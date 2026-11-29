/* Sesión física aislada: nunca manda PWM al cargar ni al preparar. */
let stSnapshot=null,stNonce=null,stReceived=0,stLayout='';
const stCards=new Map();
const stChecks={servo_voltage_compatible:'Compatibilidad del voltaje medido con este servo',usb_ctrl_supply_checked:'Alimentación USB-C/CTRL verificada: sin dos fuentes en conflicto',polarity_checked:'Polaridad de conectores comprobada',common_ground_checked:'Masa común comprobada',unloaded_and_secured:'Servos sueltos sujetos o robot sostenido, sin carga',free_travel:'Recorrido libre, sin cables ni obstáculos',physical_cutoff_accessible:'Corte físico LOAD accesible',ctrl_power_on:'CTRL alimentado',load_power_checked:'Alimentación LOAD y salida de servo comprobadas'};
for(const [key,label] of Object.entries(stChecks)){
  const l=document.createElement('label'),c=document.createElement('input');c.type='checkbox';c.id='stc_'+key;l.append(c,document.createTextNode(' '+label));$('#stChecklist').append(l);
}
async function stRequest(path,body={}){
  const response=await fetch('/api/servo-tests'+path,{method:'POST',headers:{'Content-Type':'application/json','X-Control-Token':window.controlToken||'','X-Servo-Key':$('#stKey').value},body:JSON.stringify(body)});
  const data=await response.json();
  if(!response.ok)throw Error(typeof data.detail==='string'?data.detail:JSON.stringify(data.detail));
  return data;
}
async function stAction(path,body={}){
  try{const s=await stRequest(path,body);$('#stError').textContent='';window.renderServoTests(s);return s;}
  catch(e){$('#stError').textContent=e.message;}
}
function stCurrent(){return stSnapshot?.servos.find(s=>s.name===$('#stServo').value);}
const stFields={stReference:'reference_angle',stReferenceUs:'reference_us',stMin:'minimum',stMax:'maximum',stOffset:'offset',stScale:'us_per_degree',stChannel:'channel',stAddress:'address',stPulseMin:'pulse_min',stPulseMax:'pulse_max',stVelocity:'max_velocity',stAcceleration:'max_acceleration',stLeg:'leg'};
function stLoadForm(){const s=stCurrent();if(!s)return;for(const [id,key] of Object.entries(stFields))$('#'+id).value=s[key]??'';$('#stJoint').value=s.joint;$('#stConnector').value=s.connector;$('#stInvert').checked=s.inverted;$('#stMappingChecked').checked=s.mapping_checked;$('#stReferenceChecked').checked=s.reference_checked;}
async function stSaveMapping(){
  const changes={joint:$('#stJoint').value,connector:$('#stConnector').value,inverted:$('#stInvert').checked,mapping_checked:$('#stMappingChecked').checked,reference_checked:$('#stReferenceChecked').checked};
  for(const [id,key] of Object.entries(stFields))changes[key]=$('#'+id).value===''?null:Number($('#'+id).value);
  await stAction('/mapping/'+$('#stServo').value,{changes});stNonce=null;$('#stAuthorize').checked=false;
}
function stChecklist(){const c={servo_supply_v:Number($('#stVoltage').value),head_cable_slack:$('#stHeadSlack').checked,head_out_of_order_authorized:$('#stHeadEarly').checked};for(const key of Object.keys(stChecks))c[key]=$('#stc_'+key).checked;return c;}
async function stPrepare(name){
  stNonce=null;$('#stAuthorize').checked=false;$('#stPositive').checked=$('#stNegative').checked=$('#stCorrect').checked=false;$('#stNote').value='';
  $('#stServo').value=name;stLoadForm();
  const s=await stAction('/prepare',{servo:name,checklist:stChecklist()});
  if(s)stNonce=s.authorization_id;
  stButtons();
}
async function stActivateReference(){
  const nonce=stNonce;stNonce=null;stButtons();
  await stAction('/activate-reference',{authorization_id:nonce||'',confirm_first_pulse:$('#stAuthorize').checked});
  $('#stAuthorize').checked=false;
}
function stMove(sign){stAction('/move',{delta:sign*Number($('#stStep').value)});}
function stResult(verified){return stAction('/result',{verified,observed_positive:$('#stPositive').checked,observed_negative:$('#stNegative').checked,correct_joint:$('#stCorrect').checked,note:$('#stNote').value});}
function stConfigureADC(){
  const data={verified_with_multimeter:$('#stADCVerified').checked};
  for(const label of ['ctrl','load']){const id='stADC'+label;data[label]={channel:+$('#'+id+'Channel').value,full_scale_v:+$('#'+id+'Scale').value,offset_v:+$('#'+id+'Offset').value,minimum_v:+$('#'+id+'Min').value,maximum_v:+$('#'+id+'Max').value,max_drop_v:+$('#'+id+'Drop').value};}
  stAction('/adc',data);
}
async function stDownload(){
  try{
    const r=await fetch('/api/servo-tests/results',{headers:{'X-Control-Token':window.controlToken||'','X-Servo-Key':$('#stKey').value}});const data=await r.json();if(!r.ok)throw Error(data.detail);
    const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download='servo-test-results.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  }catch(e){$('#stError').textContent=e.message;}
}
function stButtons(){
  const s=stSnapshot;if(!s)return;
  const fresh=performance.now()-stReceived<1200,access=Boolean(window.controlToken&&$('#stKey').value)&&fresh&&!s.controller_busy;
  const c=stChecklist(),checks=Object.keys(stChecks).every(k=>c[k])&&c.servo_supply_v>=4.8&&c.servo_supply_v<=6;
  const moving=access&&s.state==='CALIBRATING'&&!s.moving&&!s.abort_requested;
  for(const servo of s.servos){
    const row=stCards.get(servo.name);if(!row)continue;
    row.prepare.disabled=!access||!checks||s.output_may_hold||['FAULT','EMERGENCY_STOP'].includes(s.state)||!servo.reference_checked||!servo.mapping_checked;
    row.plus.disabled=row.minus.disabled=!(moving&&s.selected===servo.name);
    row.verified.disabled=!(access&&s.selected===servo.name&&s.commanded_angle!==null&&!s.moving);
  }
  $('#stActivate').disabled=!(access&&s.state==='READY_FOR_CALIBRATION'&&stNonce&&$('#stAuthorize').checked);
  $('#stVerified').disabled=!(access&&s.commanded_angle!==null&&!s.moving&&$('#stPositive').checked&&$('#stNegative').checked&&$('#stCorrect').checked);
  $('#stFailed').disabled=!(access&&s.commanded_angle!==null&&!s.moving);
  $('#stDisable').disabled=!(access&&s.output_may_hold&&$('#stSecured').checked);
}
window.renderServoTests=function(s){
  stSnapshot=s;stReceived=performance.now();window.servoTestActive=s.output_may_hold||s.state==='READY_FOR_CALIBRATION';
  if(s.state!=='READY_FOR_CALIBRATION')stNonce=null;
  $('#stState').textContent=`${s.state} · ${s.verified}/20 verificados por operador · ${s.output_may_hold?'PWM activo o incierto; STOP conserva señal':'ninguna salida habilitada por esta sesión'}`;
  if(s.error)$('#stError').textContent=s.error;
  const p=s.power;$('#stPower').textContent=p?`Throttled ${p.throttled===null?'desconocido':'0x'+p.throttled.toString(16)} · CTRL ${p.voltage?.ctrl?.toFixed(2)??'sin medir'} V · LOAD ${p.voltage?.load?.toFixed(2)??'sin medir'} V · mínimo ${p.minimum_v?JSON.stringify(p.minimum_v):'sin medir'} · ${p.error||'sin alerta actual'} · salida de servo: medición manual pendiente/confirmada por operador`:'Sin diagnóstico eléctrico';
  const devices=s.diagnostics?.devices;$('#stBus').textContent=s.diagnostics?.error||`PCA 0x40: ${devices?.['0x40']?.responded?'responde':'sin confirmar'} · PCA 0x41: ${devices?.['0x41']?.responded?'responde':'sin confirmar'} · una respuesta no acredita la conexión de cada motor`;
  const layout=JSON.stringify(s.servos.map(v=>[v.name,v.leg]));
  if(layout!==stLayout){stLayout=layout;stCards.clear();$('#stGroups').replaceChildren();$('#stServo').replaceChildren();}
  if(!stCards.size){
    for(let group=1;group<=7;group++){
      const section=document.createElement('section');section.className='card';const title=document.createElement('h3');title.textContent=group===7?'HEAD · PAN / TILT (referencia)':`PATA ${group}`;section.append(title);
      for(const servo of s.servos.filter(v=>group===7?v.leg===null:v.leg===group)){
        const option=document.createElement('option');option.value=servo.name;option.textContent=servo.name;$('#stServo').add(option);
        const row=document.createElement('div');row.className='st-joint';const label=document.createElement('strong'),detail=document.createElement('p');row.append(label,detail);
        const buttons={};for(const [key,text,handler] of [['config','Configurar',()=>{$('#stServo').value=servo.name;stLoadForm();}],['prepare','PREPARAR PRUEBA',()=>stPrepare(servo.name)],['plus','MOVER +',()=>stMove(1)],['minus','MOVER −',()=>stMove(-1)],['stop','DETENER',()=>stAction('/stop')],['verified','MARCAR VERIFICADO',()=>stResult(true)]]){const b=document.createElement('button');b.textContent=text;b.onclick=handler;row.append(b);buttons[key]=b;}
        section.append(row);stCards.set(servo.name,{...buttons,label,detail});
      }$('#stGroups').append(section);
    }stLoadForm();
  }
  for(const servo of s.servos){const row=stCards.get(servo.name);if(!row)continue;row.label.textContent=`${servo.joint.toUpperCase()} · ${servo.physical_status}`;row.detail.textContent=`0x${servo.address.toString(16)} / canal ${servo.channel} · ${devices?.['0x'+servo.address.toString(16)]?.responded?'comunicación OK en diagnóstico':'sin diagnóstico'} · calibración ${servo.calibration} · ${servo.connector} · objetivo ${s.selected===servo.name?s.target_angle??'—':'—'}° (no medido)`;}
  const active=s.servos.find(v=>v.name===s.selected);
  $('#stReferenceSummary').textContent=active?`${active.name}: referencia ${active.reference_angle}° / ${s.reference_pulse_us??(active.reference_us+active.offset*active.us_per_degree*(active.inverted?-1:1))} µs calculados · 0x${active.address.toString(16)} canal ${active.channel}`:'Ningún canal preparado.';
  stButtons();
};
$('#servoTestCenter').addEventListener('input',stButtons);
setInterval(stButtons,300);
// Pérdida de visibilidad cancela trayectoria. El lease del servidor cubre pérdida de red.
window.addEventListener('blur',()=>{if(window.servoTestActive)stAction('/stop');});
