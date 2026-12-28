"use strict";
const $=id=>document.getElementById(id);
let chats=[],projects=[],personas=[],models=[],current=null,busy=false,available=false,aborter=null,refreshId=0;
function notice(message="",bad=false,working=busy&&!bad){
 const node=$("notice");if(node.textContent!==message)node.textContent=message;
 node.classList.toggle("error",bad);node.classList.toggle("working",Boolean(message&&working));
}
function connection(ok,label){
 available=ok;const checking=label==="Проверка соединения";
 $("connection-status").dataset.state=ok?"online":checking?"checking":"offline";
 $("connection").textContent=label;$("refresh").classList.toggle("is-refreshing",checking);
 $("refresh").setAttribute("aria-busy",String(checking));controls();
}
function controls(){
 const disabled=busy||!available;
 $("models").disabled=busy;$("personas").disabled=busy;$("projects").disabled=busy;
 $("refresh").disabled=busy;$("new").disabled=busy;
 $("send").disabled=busy?false:disabled||!$("models").value||!$("prompt").value.trim();
 $("send-icon").toggleAttribute("hidden",busy);$("stop-icon").toggleAttribute("hidden",!busy);
 $("send").setAttribute("aria-label",busy?"Остановить":"Отправить");
 if(!busy)$("notice").classList.remove("working");
}
function showLogin(){refreshId++;available=false;current=null;chats=[];projects=[];personas=[];models=[];$("messages").replaceChildren();$("chats").replaceChildren();$("prompt").value="";resizeComposer();drawer(false);$("shell").hidden=true;$("login").hidden=false;$("pair-result").hidden=true;$("login-description").hidden=false;$("setup-key").value="";$("copy-label").textContent="Скопировать";$("login-form").hidden=false;}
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
 const filtered=chats.filter(c=>String(c.title||"Новый чат").toLocaleLowerCase().includes(q));
 for(const chat of filtered){
  const b=document.createElement("button");b.type="button";b.textContent=chat.title||"Новый чат";
  const active=current?.id===chat.id;b.classList.toggle("active",active);if(active)b.setAttribute("aria-current","true");
  b.disabled=busy;b.onclick=()=>loadChat(chat.id);$("chats").append(b);
 }
 if(!filtered.length){const empty=document.createElement("p");empty.className="history-empty";empty.textContent=q?"Ничего не найдено":"Нет чатов";$("chats").append(empty);}
}
function message(role,text,animate=false){
 const fromUser=role==="user",node=document.createElement("article");
 node.className="message "+(fromUser?"user":"assistant");
 if(animate)node.classList.add("message-enter");
 if(animate&&!fromUser&&!text)node.classList.add("pending");
 const head=document.createElement("div");head.className="message-head";
 if(!fromUser){const icon=document.createElement("img");icon.src="/icon.svg";icon.alt="";icon.width=21;icon.height=21;head.append(icon);}
 const tag=document.createElement("small");tag.textContent=fromUser?"Вы":(current?.persona_name||current?.persona_profile_name||"EIDRUM");head.append(tag);
 const content=document.createElement("div");content.className="content";content.textContent=text||"";
 node.append(head,content);$("messages").append(node);return content;
}
function bottom(){$("messages").scrollTop=$("messages").scrollHeight;}
function renderMessages(){
 $("messages").replaceChildren();
 if(!current?.messages?.length){
  const empty=document.createElement("div");empty.className="empty";
  const mark=document.createElement("img");mark.src="/icon.svg";mark.alt="";mark.className="brand-icon";mark.width=90;mark.height=90;
  const title=document.createElement("strong");title.className="wordmark";wordmark(title);
  const label=document.createElement("p");label.textContent="Начни диалог";
  empty.append(mark,title,label);$("messages").append(empty);
 }else for(const m of current.messages){if(m.role==="user"||m.role==="assistant")message(m.role,m.content);}
 const title=$("chat-title");title.classList.toggle("brand-title",!current);
 if(current)title.textContent=current.title||"Новый чат";else wordmark(title);
 bottom();
}
function wordmark(node){const dot=document.createElement("span");dot.textContent=".";node.replaceChildren(document.createTextNode("EIDRUM"),dot);}
const narrow=window.matchMedia("(max-width: 680px)");
function drawer(open){
 const sidebar=$("sidebar"),wasOpen=sidebar.classList.contains("open");open=Boolean(open&&narrow.matches);
 sidebar.classList.toggle("open",open);$("shade").hidden=!open;$("menu").setAttribute("aria-expanded",String(open));
 if(narrow.matches){sidebar.inert=!open;sidebar.setAttribute("aria-hidden",String(!open));}
 else{sidebar.inert=false;sidebar.removeAttribute("aria-hidden");}
 if(open&&!wasOpen)$("close").focus({preventScroll:true});
 if(!open&&wasOpen&&narrow.matches)$("menu").focus({preventScroll:true});
}
function resizeComposer(){
 const field=$("prompt");field.style.height="auto";field.style.height=Math.max(44,Math.min(132,field.scrollHeight))+"px";
}
function viewport(){
 const v=window.visualViewport;
 if(!v||Math.abs(v.scale-1)>.02)return;
 document.documentElement.style.setProperty("--app-height",Math.round(v.height)+"px");
 document.body.classList.toggle("keyboard-open",window.innerHeight-v.height>100);
}
narrow.addEventListener?.("change",()=>drawer(false));
document.addEventListener("keydown",e=>{if(e.key==="Escape"&&$("sidebar").classList.contains("open"))drawer(false);});
window.visualViewport?.addEventListener("resize",viewport);
window.addEventListener("resize",viewport);
viewport();drawer(false);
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
  message("user",prompt,true);$("prompt").value="";resizeComposer();const result=message("assistant","",true);bottom();
  const r=await fetch("/api/chats/"+current.id+"/send",{method:"POST",headers:{"Content-Type":"application/json"},credentials:"same-origin",body:JSON.stringify({message:prompt,model,model_policy:"fixed",review:"auto",grounding:"auto"}),signal:controller.signal});
  if(r.status===401){showLogin();throw Error("Войди снова");}
  if(!r.ok)throw Error((await r.json()).error||"Ошибка генерации");
  if(!r.body)throw Error("Поток недоступен");
  const reader=r.body.getReader(),decoder=new TextDecoder();let buffer="";
  function frame(line){
   if(!line.trim())return;
   const f=JSON.parse(line);
   if(f.type==="delta"){result.parentElement.classList.remove("pending");result.textContent+=f.text;bottom();notice("Генерация…");}
   else if(f.type==="error")throw Error(f.message||"Ошибка генерации");
   else if(f.type==="done"){finished=true;notice(f.tokens_per_second?f.tokens_per_second+" токенов/с":"Ответ готов",false,false);}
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
$("login-form").addEventListener("submit",async e=>{e.preventDefault();$("login-error").textContent="";const btn=e.target.querySelector("button");btn.disabled=true;const key=$("key").value.trim();try{const result=await api("/auth/login","POST",{key});$("key").value="";if(result.setupKey){$("login-form").hidden=true;$("login-description").hidden=true;$("setup-key").value=result.setupKey;$("pair-result").hidden=false;}else await enter();}catch(e){$("login-error").textContent=e.message;}finally{btn.disabled=false;}});
async function enter(){$("setup-key").value="";$("pair-result").hidden=true;$("login").hidden=true;$("shell").hidden=false;renderMessages();await refresh();}
$("copy-key").onclick=async()=>{try{await navigator.clipboard.writeText($("setup-key").value);$("copy-label").textContent="Скопировано";}catch{$("setup-key").focus();$("setup-key").select();}};
$("pair-continue").onclick=enter;
$("logout").onclick=async()=>{if(busy)aborter?.abort();try{await api("/auth/logout","POST",{});}catch{}showLogin();};
$("new").onclick=startNew;$("filter").oninput=renderChats;$("menu").onclick=()=>drawer(true);$("close").onclick=()=>drawer(false);$("shade").onclick=()=>drawer(false);
$("refresh").onclick=refresh;$("prompt").oninput=()=>{resizeComposer();controls();};$("models").onchange=controls;$("composer").onsubmit=e=>{e.preventDefault();send();};
document.addEventListener("visibilitychange",()=>{if(!document.hidden&&!busy&&!$("shell").hidden)refresh();});
window.addEventListener("online",()=>{if(!busy&&!$("shell").hidden)refresh();});
window.addEventListener("offline",()=>connection(false,"Нет интернета"));
(async()=>{try{const result=await api("/auth/status");if(result.authenticated){$("shell").hidden=false;renderMessages();await refresh();}else showLogin();}catch(e){showLogin();$("login-error").textContent=e.message;}})();
if("serviceWorker" in navigator)navigator.serviceWorker.register("/sw.js").catch(()=>{});
