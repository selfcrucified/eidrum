// Small DOM/HTTP contract smoke test; not a substitute for a real browser.
// This executes the actual client script, including its async bootstrap, in
// Node and guards against losing the startup and composer handler tail again.
const assert = require('node:assert/strict');
require('./shunt_runtime_smoke.js');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const web = path.join(__dirname, '..', 'eidrum', 'web');
const html = fs.readFileSync(path.join(web, 'index.html'), 'utf8');
class Element {
  constructor(tag='div') {
    this.tagName=tag.toUpperCase(); this.children=[]; this._text=''; this._value='';
    this.classList={add(){},remove(){},toggle(){}};this.dataset={}; this.style={};
    this.disabled=false;this.checked=false;this.open=false;this.hidden=false;
  }
  get textContent(){return this._text+this.children.map(c=>c.textContent||'').join('');}
  set textContent(value){this._text=String(value);this.children=[];}
  get value(){return this._value;}
  set value(value){this._value=String(value);}
  get options(){return this.children;}
  get selectedOptions(){return this.options.filter(o=>o.value===this.value);}
  append(...nodes){for(const node of nodes){node.parentElement=this;this.children.push(node);if(this.tagName==='SELECT'&&this.children.length===1)this.value=node.value;}}
  replaceChildren(...nodes){this.children=[];this._text='';this._value='';this.append(...nodes);if(this.tagName==='SELECT'&&nodes.length)this.value=nodes[0].value;}
  add(node){this.append(node);if(this.options.length===1)this.value=node.value;}
  querySelector(tag){if(!this._selectors)this._selectors={};return this._selectors[tag]??=new Element(tag);}
  querySelectorAll(){return [];}
  showModal(){this.open=true;}
  close(){this.open=false;}
  setAttribute(){} addEventListener(){} focus(){} scrollIntoView(){}
}
class Option extends Element {constructor(label,value){super('option');this.textContent=label;this.value=value;}}
const elements=new Map([...html.matchAll(/<([a-z]+)\b[^>]*\bid="([^"]+)"/g)].map(m=>[m[2],new Element(m[1])]));
const el=id=>elements.get(id);
el('route-mode').value='auto';el('review-mode').value='off';el('thinking-mode').value='auto';el('thinking-depth').value='quick';el('grounding-mode').checked=true;
const profile={id:1,is_default:true,name:'EIDRUM',persona:'Характер',model:'',memory_mode:'shared'};
const chat={id:'a'.repeat(32),model:'mock:8b',title:'Тест',persona_name:'EIDRUM',persona_profile_id:1,project_id:null,memory_mode:'shared',messages:[]};
let created=false,sendPayload=null,sendFailure=false;
let preferences={enabled:false,roles:{fast:'',code:'',deep:'',vision:''}};
const ground={status:'warning',sources:[{id:'E1',kind:'tool',label:'get_system_status',preview:'RAM 37%'}],claim_audit:{checked:2,matched:1,issues:[{kind:'metric',value:'RAM 95%',sources:['E1']}],weak_only_sources:[],skipped_truncated:0,limited:false}};
const route={kind:'chat',reason:'ordinary_chat',model_selection:{base_model:'mock:8b',selected_model:'coder:7b',role:'code',reason:'configured_specialist',switched:true},thinking:{mode:'auto',enabled:true,reason:'complex_turn',depth:'quick',budget:512,status:'completed',observed:true}};
const response=data=>new Response(JSON.stringify(data),{status:200,headers:{'Content-Type':'application/json'}});
async function fetch(url,options={}){
  const method=options.method||'GET';const payload=options.body?JSON.parse(options.body):null;
  if(url==='/api/bootstrap')return response({token:'test-token',default_persona:'Характер',default_persona_id:1,default_persona_name:'EIDRUM',chats:created?[chat]:[],projects:[]});
  assert.equal(options.headers['X-Eidrum-Token'],'test-token');
  if(url==='/api/models')return response({online:true,models:['mock:8b','coder:7b','mock-vl:8b']});
  if(url==='/api/personas')return response({personas:[profile]});
  if(url==='/api/model-routing'){
    if(method==='PUT')preferences=payload;
    return response(preferences);
  }
  if(url==='/api/model-routing/recommend'){
    if(payload.report==='depth report')return response({kind:'thinking_depth',model:'mock:8b',eligible:true,suggestions:{code:{depth:'quick',budget:512,reason:'quality_gain_without_regression'},deep:{depth:null,reason:'no_quality_gain'}},evidence:{code:{quick:{budget:512,passed:6,total:6,complete:6,truncated:0,median_warm_s:1,warm_samples:6}}}});
    assert.equal(payload.report,'test report');
    return response({suggestions:{fast:{model:'mock:8b',reason:'quality_lead'},code:{model:null,reason:'quality_below_threshold'},deep:{model:null,reason:'quality_below_threshold'}},evidence:{fast:[{model:'mock:8b',passed:4,total:4,median_warm_s:.1,warm_samples:3,observed_vram_mib:4000}]},same_host:true,excluded:[]});
  }
  if(url==='/api/chats'&&method==='POST'){created=true;return response(chat);}
  if(url==='/api/chats/'+chat.id)return response(chat);
  if(url==='/api/chats/'+chat.id+'/send'){
    sendPayload=payload;
    if(sendFailure)return new Response(JSON.stringify({error:"Тестовая ошибка"}),{status:500});
    chat.messages=[{id:1,role:'user',content:payload.message},{id:2,role:'assistant',content:'Ответ',routing_result:route,grounding_result:ground}];
    return new Response([{type:'route',route},{type:'thinking',phase:'thinking'},{type:'delta',text:'Ответ'},{type:'done',tokens_per_second:1,route,grounding:ground}].map(x=>JSON.stringify(x)+'\n').join(''));
  }
  throw Error('Unexpected request: '+method+' '+url);
}
const document={getElementById:el,createElement:tag=>new Element(tag),createTextNode:text=>({textContent:text})};
const mascotEvents=[];const EidrumShunt={sync:s=>mascotEvents.push(["sync",{...s}]),setState:s=>mascotEvents.push(["state",s]),frame:f=>mascotEvents.push(["frame",f.type])};
const context=vm.createContext({document,Option,fetch,AbortController,TextDecoder,console,setTimeout,clearTimeout,setInterval,clearInterval,EidrumShunt});
const wait=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
  // The actual script executes its bootstrap IIFE as soon as it is evaluated.
  await vm.runInContext(fs.readFileSync(path.join(web,'app.js'),'utf8'),context);
  await wait();
  assert.equal(el('status').textContent,'Ollama подключён');
  assert.equal(el('prompt').disabled,false);
  assert.equal(el('notice').textContent,'');
  assert.equal(typeof el('composer').onsubmit,'function');
  await el('model-routing-open').onclick();
  assert.equal(el('model-routing-dialog').open,true);
  el('model-routing-code').value='coder:7b';
  el('model-calibration-file').files=[{size:11,text:async()=>'test report'}];
  await el('model-calibration-preview').onclick();
  assert.match(el('model-calibration-results').textContent,/4\/4/);
  assert.equal(preferences.roles.fast,'');
  el('model-calibration-apply').onclick();
  assert.equal(el('model-routing-fast').value,'mock:8b');
  assert.equal(el('model-routing-code').value,'coder:7b');
  assert.equal(preferences.enabled,false);
  assert.equal(preferences.roles.fast,'');
  el('model-calibration-file').files=[{size:12,text:async()=>'depth report'}];
  await el('model-calibration-preview').onclick();
  assert.match(el('model-calibration-results').textContent,/512 ток/);
  assert.equal(el('model-calibration-apply').disabled,true);
  el('model-calibration-apply').onclick();
  assert.equal(el('model-routing-fast').value,'mock:8b');
  el('model-routing-enabled').checked=true;
  el('model-routing-code').value='coder:7b';
  await el('model-routing-save').onclick();
  assert.equal(preferences.roles.code,'coder:7b');
  assert.equal(preferences.enabled,true);
  assert.equal(el('model-routing-dialog').open,false);
  el('prompt').value='Напиши скрипт на Python';
  await vm.runInContext('send()',context);
  assert.equal(sendPayload.model_policy,'auto');
  assert.equal(sendPayload.thinking,'auto');
  assert.equal(sendPayload.thinking_depth,'quick');
  assert.equal(sendPayload.model,'mock:8b');
  assert.match(el('messages').textContent,/coder:7b/);
  assert.match(el('messages').textContent,/Мышление завершено/);
  assert.match(el('messages').textContent,/лимит 512 ток/);
  assert.match(el('messages').textContent,/1 из 2 совпали/);
  assert.match(el('messages').textContent,/Не совпадает с текущим показанием: RAM 95% \[E1\]/);
  assert.equal(el('models').value,'mock:8b');
  assert.equal(el('notice').textContent,'');
  // Persisted logical proof is shown in ordinary readable text after reload.
  await vm.runInContext('renderMessages([{id:3,role:"assistant",content:"Условия противоречат друг другу.",routing_result:{kind:"reasoning",logic_proof:{status:"inconsistent",steps:["Конфликтующее условие: A."]}}}])',context);
  assert.match(el('messages').textContent,/Логическая проверка · противоречие/);
  assert.match(el('messages').textContent,/Конфликтующее условие: A\./);
  assert.match(el('messages').textContent,/не проверка фактов о мире/);
  assert.ok(mascotEvents.some(([kind,s])=>kind==="sync"&&s.active===false));
  assert.ok(mascotEvents.some(([kind,s])=>kind==="state"&&s==="thinking"));
  assert.deepEqual(mascotEvents.filter(([kind])=>kind==="frame").map(([,s])=>s),["route","thinking","delta","done"]);
  await vm.runInContext('current={...current,persona_profile_id:2,persona_name:"Другой"};controls()',context);
  assert.equal(mascotEvents.filter(([kind])=>kind==="sync").at(-1)[1].active,false);
  await vm.runInContext('current={...current,persona_profile_id:1,persona_name:"EIDRUM"};controls()',context);
  assert.equal(mascotEvents.filter(([kind])=>kind==="sync").at(-1)[1].active,false);
  sendFailure=true;el('prompt').value='Проверка ошибки';
  assert.equal(await vm.runInContext('send()',context),false);
  assert.ok(mascotEvents.some(([kind,s])=>kind==="state"&&s==="error"));
  assert.equal(el('notice').textContent,'Тестовая ошибка');
  console.log('Web runtime smoke passed: bootstrap, configuration, composer, selected-model trace and Shunt NPC lifecycle');
})().catch(error=>{console.error(error);process.exit(1);});
