/* DOM mínimo y fetch falso: verifica enlaces y bloqueos, nunca contacta al robot. */
const assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const elements=new Map();
class Element{
 constructor(tag='div'){this.tagName=tag.toUpperCase();this.children=[];this.options=[];this.value='';this.checked=false;this.disabled=false;this.textContent='';}
 set id(v){this._id=v;elements.set('#'+v,this);}get id(){return this._id;}
 append(...items){this.children.push(...items);}add(x){this.options.push(x);if(!this.value)this.value=x.value;}
 replaceChildren(){this.children=[];this.options=[];this.value='';}addEventListener(){}click(){if(this.onclick)return this.onclick();}
}
const $=id=>{if(!elements.has(id))elements.set(id,new Element(id==='#stServo'?'select':'div'));return elements.get(id);};
let now=0,calls=[],response;
const ctx={$,console,setText:(element,text)=>{element.textContent=text;},document:{createElement:t=>new Element(t),createTextNode:t=>t},window:{controlToken:null,addEventListener(){}},performance:{now:()=>now},setInterval(){},setTimeout(){},Blob,URL,fetch:async(url,options)=>{calls.push({url,body:JSON.parse(options.body||'{}')});return {ok:true,json:async()=>structuredClone(response)};}};
vm.createContext(ctx);vm.runInContext(fs.readFileSync('frontend/js/servo-tests.js','utf8'),ctx);
const servo={name:'leg1_coxa',leg:1,joint:'coxa',connector:'test',address:65,channel:15,reference_checked:true,mapping_checked:true,reference_angle:40,reference_us:1500,minimum:35,maximum:45,offset:0,us_per_degree:10,pulse_min:1000,pulse_max:2000,max_velocity:5,max_acceleration:10,physical_status:'SIN PROBAR',calibration:'PENDING'};
const base={state:'DISARMED',selected:null,output_may_hold:false,commanded_angle:null,target_angle:null,moving:false,error:null,power:null,diagnostics:null,verified:0,servos:[servo,{...servo,name:'head_pan',leg:null,joint:'pan',channel:0}],abort_requested:false,controller_busy:false};
const evaluate=code=>vm.runInContext(code,ctx);
(async()=>{
 const disabled=id=>$(id).disabled;
 const render=s=>ctx.window.renderServoTests(s);
 const coxa2={...servo,name:'leg2_coxa',leg:2,channel:12};
 base.servos.push(coxa2);
 render(base);
 assert.equal(calls.length,0);
 assert.equal(disabled('#stPlus'),true);
 assert.equal(disabled('#stPrepareButton'),true);
 ctx.window.controlToken='fake-owner';$('#stKey').value='fake-key';$('#stVoltage').value='5.5';
 for(const [id,el] of elements)if(id.startsWith('#stc_'))el.checked=true;
 evaluate('stButtons()');
 assert.equal(disabled('#stPrepareButton'),false);

 // Seleccionar el canal 12 nunca autoriza automáticamente la excepción.
 $('#stServo').value='leg2_coxa';evaluate('stSelectChannel()');
 assert.equal($('#stChannel12Option').hidden,false);
 assert.equal(disabled('#stPrepareButton'),true);
 $('#stChannel12').checked=true;evaluate('stButtons()');
 assert.equal(disabled('#stPrepareButton'),false);
 response={...base,state:'READY_FOR_CALIBRATION',selected:'leg2_coxa',authorization_id:'one-use'};
 await evaluate('stPrepare()');
 assert.equal(calls.length,1);
 assert.equal(calls[0].url,'/api/servo-tests/prepare');
 assert.equal(calls[0].body.checklist.channel_12_diagnostic,true);
 assert.equal(disabled('#stActivate'),true);
 assert.equal(disabled('#stPlus'),true);
 $('#stAuthorize').checked=true;evaluate('stButtons()');
 assert.equal(disabled('#stActivate'),false);
 response={...base,state:'CALIBRATING',selected:'leg2_coxa',output_may_hold:true,commanded_angle:40,target_angle:40};
 $('#stStep').value='1';
 await evaluate('stActivateReference()');
 assert.equal(calls.at(-1).url,'/api/servo-tests/activate-reference');
 assert.equal(calls.at(-1).body.confirm_first_pulse,true);
 assert.equal($('#stServo').disabled,true);
 assert.equal(disabled('#stPlus'),false);
 await evaluate('stMove(1)');
 assert.equal(calls.at(-1).body.delta,1);
 render({...response,commanded_angle:45});
 assert.equal(disabled('#stPlus'),true);
 assert.equal(disabled('#stMinus'),false);
 render({...response,state:'STOPPED',abort_requested:true});
 assert.equal(disabled('#stPlus'),true);
 render({...response,controller_busy:true});
 assert.equal(disabled('#stPlus'),true);
 render(response);now+=1300;evaluate('stButtons()');
 assert.equal(disabled('#stPlus'),true);
 assert.equal(disabled('#stDisable'),true);
 render(response);$('#stSecured').checked=true;evaluate('stButtons()');
 assert.equal(disabled('#stDisable'),false);
 render(base);$('#stServo').value='leg1_coxa';evaluate('stSelectChannel()');
 assert.equal($('#stChannel12Option').hidden,true);
 assert.equal(evaluate('stChecklist().channel_12_diagnostic'),false);
 assert.equal($('#stAuthorize').checked,false);
 console.log('Banco de servos: selección, autorización individual, límites, STOP y caducidad correctos.');
})().catch(e=>{console.error(e);process.exitCode=1;});
