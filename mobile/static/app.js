"use strict";
const $=id=>document.getElementById(id);
let chats=[],projects=[],personas=[],models=[],current=null,busy=false,available=false,aborter=null,refreshId=0;
function notice(message="",bad=false){$("notice").textContent=message;$("notice").classList.toggle("error",bad);}
function connection(ok,label){available=ok;$("dot").classList.toggle("online",ok);$("connection").textContent=label;controls();}
function controls(){const disabled=busy||!available;$("models").disabled=busy;$("personas").disabled=busy;$("projects").disabled=busy;$("refresh").disabled=busy;$("new").disabled=busy;$("send").disabled=busy?false:disabled||!$("models").value||!$("prompt").value.trim();$("send").textContent=busy?"■":"↑";$("send").setAttribute("aria-label",busy?"Остановить":"Отправить");}
function showLogin(){refreshId++;available=false;current=null;chats=[];projects=[];personas=[];models=[];$("messages").replaceChildren();$("chats").replaceChildren();$("prompt").value="";$("shell").hidden=true;$("login").hidden=false;$("pair-result").hidden=true;$("setup-key").value="";$("login-form").hidden=false;}
async function api(path,method="GET",body=null,signal){
 const options={method,credentials:"same-origin",cache:"no-store",signal};
 if(method!=="GET"){options.headers={"Content-Type":"application/json"};options.body=JSON.stringify(body??{});}
 const r=await fetch(path,options);
 if(r.status===401){showLogin();throw Error("Войди снова");}
 let data;try{data=await r.json();}catch{throw Error("Неполный ответ сервера");}
 if(!r.ok)throw Error(data.error||"Ошибка сервера");
 return data;
}
function fill(select,items,selected=""){
 select.replaceChildren();for(const item of items){select.add(new Option(item.label,item.value));}
 if(items.some(i=>String(i.value)===String(selected)))select.value=String(selected);
}
function options(){
 const selected=$("models").value;
 fill($("models"),models.map(m=>({label:m,value:m})),current?.model||selected);
 fill($("personas"),personas.map(p=>({label:p.name,value:p.id})),current?.persona_profile_id||$("personas").value);
 fill($("projects"),[{label:"Без проекта",value:""},...projects.filter(p=>!p.archived).map(p=>({label:p.name,value:p.id}))],current?.project_id??$("projects").value);
 $("new-settings").hidden=Boolean(current);
 controls();
}
function renderChats(){
 const q=$("filter").value.trim().toLocaleLowerCase();
 $("chats").replaceChildren();
 for(const chat of chats.filter(c=>String(c.title||"Новый чат").toLocaleLowerCase().includes(q))){
  const b=document.createElement("button");b.type="button";b.textContent=chat.title||"Новый чат";b.classList.toggle("active",current?.id===chat.id);b.disabled=busy;b.onclick=()=>loadChat(chat.id);$("chats").append(b);
 }
}
function message(role,text){
 const node=document.createElement("article");node.className="message "+(role==="user"?"user":"assistant");
 const tag=document.createElement("small");tag.textContent=role==="user"?"Вы":(current?.persona_name||current?.persona_profile_name||"EIDRUM");
 const content=document.createElement("div");content.className="content";content.textContent=text||"";
 node.append(tag,content);$("messages").append(node);return content;
}
function bottom(){$("messages").scrollTop=$("messages").scrollHeight;}
function renderMessages(){
 $("messages").replaceChildren();
 if(!current?.messages?.length){const empty=document.createElement("div");empty.className="empty";const mark=document.createElement("strong");mark.textContent="EIDRUM.";empty.append(mark,document.createTextNode("Начни диалог"));$("messages").append(empty);}
 else for(const m of current.messages){if(m.role==="user"||m.role==="assistant")message(m.role,m.content);}
 $("chat-title").textContent=current?.title||"EIDRUM.";bottom();
}
function drawer(open){$("sidebar").classList.toggle("open",open);$("shade").hidden=!open;}
async function syncChats(){const d=await api("/api/bootstrap");chats=d.chats||[];projects=d.projects||[];renderChats();}
async function refresh(){
 if(busy)return;
 const seq=++refreshId;
 connection(false,"Проверка соединения");notice();
 try{
  const data=await api("/api/bootstrap");
  const [m,p]=await Promise.all([api("/api/models"),api("/api/personas")]);
  if(seq!==refreshId)return;
  chats=data.chats||[];projects=data.projects||[];models=m.models||[];personas=p.personas||[];
  if(current?.id){current=await api("/api/chats/"+current.id);renderMessages();}
  connection(Boolean(m.online),m.online?"Dude · онлайн":"Ollama отключен");options();renderChats();
 }catch(e){if(seq===refreshId){connection(false,"Нет соединения");notice(e.message,true);}}
}
async function loadChat(id){
 if(busy)return;
 const seq=++refreshId;
 try{const data=await api("/api/chats/"+id);if(seq!==refreshId)return;current=data;options();renderMessages();renderChats();drawer(false);notice();}
 catch(e){notice(e.message,true);}
}
function startNew(){if(busy)return;refreshId++;current=null;options();renderMessages();renderChats();drawer(false);notice();}
async function send(){
 if(busy){aborter?.abort();return;}
 const prompt=$("prompt").value.trim(),model=$("models").value;
 if(!prompt||!model||!available)return;
 busy=true;controls();renderChats();notice("Подготовка ответа…");
 let finished=false;
 const controller=new AbortController();aborter=controller;
 try{
  if(!current){
   const persona=$("personas").value,project=$("projects").value;
   current=await api("/api/chats","POST",{model,project_id:project?Number(project):null,...(persona?{persona_profile_id:Number(persona)}:{})},controller.signal);
   options();renderMessages();await syncChats();
  }
  if($("messages").querySelector(".empty"))$("messages").replaceChildren();
  message("user",prompt);$("prompt").value="";const result=message("assistant","");bottom();
  const r=await fetch("/api/chats/"+current.id+"/send",{method:"POST",headers:{"Content-Type":"application/json"},credentials:"same-origin",body:JSON.stringify({message:prompt,model,model_policy:"fixed",review:"auto",grounding:"auto"}),signal:controller.signal});
  if(r.status===401){showLogin();throw Error("Войди снова");}
  if(!r.ok)throw Error((await r.json()).error||"Ошибка генерации");
  if(!r.body)throw Error("Поток недоступен");
  const reader=r.body.getReader(),decoder=new TextDecoder();let buffer="";
  function frame(line){
   if(!line.trim())return;
   const f=JSON.parse(line);
   if(f.type==="delta"){result.textContent+=f.text;bottom();notice("Генерация…");}
   else if(f.type==="error")throw Error(f.message||"Ошибка генерации");
   else if(f.type==="done"){finished=true;notice(f.tokens_per_second?f.tokens_per_second+" токенов/с":"Ответ готов");}
   else if(f.type==="thinking")notice("Модель обдумывает…");
   else if(f.type==="review")notice("Проверка ответа…");
  }
  try{
   for(;;){const {done,value}=await reader.read();if(done)break;buffer+=decoder.decode(value,{stream:true});const lines=buffer.split("\n");buffer=lines.pop();for(const line of lines)frame(line);}
   buffer+=decoder.decode();if(buffer.trim())frame(buffer);
  }finally{reader.releaseLock();}
  if(!finished)throw Error("Поток оборвался. Проверь историю перед повтором.");
 }catch(e){notice(e.name==="AbortError"?"Остановлено на телефоне. Двигатель может ещё завершать запрос.":e.message,true);}
 finally{
  controller.abort();aborter=null;busy=false;
  if(!$("shell").hidden&&current?.id){try{current=await api("/api/chats/"+current.id);renderMessages();await syncChats();}catch(e){notice(e.message,true);}}
  controls();renderChats();options();
 }
}
$("login-form").addEventListener("submit",async e=>{e.preventDefault();$("login-error").textContent="";const btn=e.target.querySelector("button");btn.disabled=true;const key=$("key").value.trim();try{const result=await api("/auth/login","POST",{key});$("key").value="";if(result.setupKey){$("login-form").hidden=true;$("setup-key").value=result.setupKey;$("pair-result").hidden=false;}else await enter();}catch(e){$("login-error").textContent=e.message;}finally{btn.disabled=false;}});
async function enter(){$("setup-key").value="";$("pair-result").hidden=true;$("login").hidden=true;$("shell").hidden=false;renderMessages();await refresh();}
$("copy-key").onclick=async()=>{try{await navigator.clipboard.writeText($("setup-key").value);$("copy-key").textContent="Скопировано";}catch{$("setup-key").focus();$("setup-key").select();}};
$("pair-continue").onclick=enter;
$("logout").onclick=async()=>{if(busy)aborter?.abort();try{await api("/auth/logout","POST",{});}catch{}showLogin();};
$("new").onclick=startNew;$("filter").oninput=renderChats;$("menu").onclick=()=>drawer(true);$("close").onclick=()=>drawer(false);$("shade").onclick=()=>drawer(false);
$("refresh").onclick=refresh;$("prompt").oninput=controls;$("models").onchange=controls;$("composer").onsubmit=e=>{e.preventDefault();send();};
document.addEventListener("visibilitychange",()=>{if(!document.hidden&&!busy&&!$("shell").hidden)refresh();});
window.addEventListener("online",()=>{if(!busy&&!$("shell").hidden)refresh();});
window.addEventListener("offline",()=>connection(false,"Нет интернета"));
(async()=>{try{const result=await api("/auth/status");if(result.authenticated){$("shell").hidden=false;renderMessages();await refresh();}else showLogin();}catch(e){showLogin();$("login-error").textContent=e.message;}})();
if("serviceWorker" in navigator)navigator.serviceWorker.register("/sw.js").catch(()=>{});
