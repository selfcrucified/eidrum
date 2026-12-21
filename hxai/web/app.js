"use strict";
const $=id=>document.getElementById(id);
let token="", defaultPersona="", chats=[], current=null, models=[], online=false, busy=false, aborter=null;
const hint="Enter — отправить · Shift+Enter — новая строка";
function notice(text=""){ $("notice").textContent=text; }
async function api(path,method="GET",body) {
  const options={method};
  if(method!=="GET") {
    options.headers={"Content-Type":"application/json","X-HX-Token":token};
    options.body=JSON.stringify(body??{});
  }
  const response=await fetch(path,options);
  const data=await response.json();
  if(!response.ok) throw new Error(data.error||"Ошибка сервера");
  return data;
}
function controls(){
  $("new").disabled=busy;
  $("settings").disabled=busy||!current;
  $("models").disabled=busy||!models.length;
  $("prompt").disabled=busy||!online||!models.length;
  $("send").disabled=!busy&&(!online||!models.length||!$("prompt").value.trim());
  $("send").textContent=busy?"■":"↑";
  $("send").setAttribute("aria-label",busy?"Остановить вывод":"Отправить");\n  $("send").title=busy?"Остановить вывод ответа":"Отправить сообщение";
  $("refresh").disabled=busy;
  renderChats();
}
function renderChats(){
  $("chats").replaceChildren();
  for(const chat of chats){
    const row=document.createElement("div");
    row.className="chat-entry"+(current?.id===chat.id?" active":"");
    const link=document.createElement("button");
    link.className="chat-link"; link.textContent=chat.title; link.title=chat.title;
    link.disabled=busy;
    link.onclick=()=>loadChat(chat.id);
    const del=document.createElement("button");
    del.className="chat-delete"; del.textContent="×"; del.disabled=busy;
    del.setAttribute("aria-label","Удалить чат "+chat.title);
    del.onclick=async()=>{
      if(!confirm("Удалить этот чат без возможности восстановления?"))return;
      try {
        await api("/api/chats/"+chat.id,"DELETE");
        if(current?.id===chat.id){current=null; $("prompt").value=""; renderMessages([]);}
        await syncChats(); populateModels(); controls();
      } catch(e){notice(e.message);}
    };
    row.append(link,del); $("chats").append(row);
  }
}
function message(role,content){
  const node=document.createElement("article");
  node.className="message "+role;
  const label=document.createElement("div");
  label.className="message-role"; label.textContent=role==="user"?"Ты":"HEXAI";
  const text=document.createElement("div");
  text.className="message-content"; text.textContent=content;
  node.append(label,text); $("messages").append(node);
  return text;
}
function scrollDown(){ $("conversation").scrollTop=$("conversation").scrollHeight; }
function renderMessages(messages){
  $("messages").replaceChildren();
  $("empty").hidden=messages.length>0;
  $("empty").querySelector("p").textContent=online&&models.length?"Выбери локальную модель и начни диалог.":"Запусти Ollama и установи модель, затем обнови список.";
  for(const m of messages)message(m.role,m.content);
  scrollDown();
}
async function syncChats(){
  const data=await api("/api/bootstrap"); chats=data.chats; renderChats();
}
function populateModels(){
  const preferred=current?.model||$("models").value;
  $("models").replaceChildren();
  if(!models.length){
    const opt=document.createElement("option"); opt.textContent=online?"Нет моделей":"Ollama недоступен"; opt.value=""; $("models").append(opt);
  } else {
    for(const model of models){
      const opt=document.createElement("option"); opt.textContent=model; opt.value=model; $("models").append(opt);
    }
    if(models.includes(preferred))$("models").value=preferred;
  }
}
async function refreshModels(){
  $("status").textContent="Проверка...";
  try {
    const data=await api("/api/models");
    online=data.online; models=data.models;
    $("status").textContent=online ? "Ollama подключён" : "Ollama недоступен";
    $("status-dot").className="dot "+(online?"online":"offline");
    if(!online)notice(data.error); else if(!models.length)notice("Установи модель в Ollama и обнови список."); else notice();
  } catch(e){online=false; models=[]; notice(e.message); $("status").textContent="Ошибка подключения"; $("status-dot").className="dot offline";}
  populateModels(); controls();
}
async function loadChat(id){
  if(busy)return;
  try {
    current=await api("/api/chats/"+id); notice(); populateModels();
    renderMessages(current.messages); controls(); $("sidebar").classList.remove("open");
    $("metrics").textContent=hint;
  } catch(e){notice(e.message);}
}
async function newChat(){
  if(busy)return;
  try {
    current=await api("/api/chats","POST",{model:$("models").value,persona:defaultPersona});
    await syncChats(); renderMessages([]); notice(); controls();
    $("sidebar").classList.remove("open"); $("prompt").focus(); $("metrics").textContent=hint;
  } catch(e){notice(e.message);}
}
async function send(){
  if(busy){aborter?.abort();return;}
  const text=$("prompt").value.trim(), model=$("models").value;
  if(!text||!model||!online)return;
  busy=true; controls();
  if(!current){
    try{
      current=await api("/api/chats","POST",{model,persona:defaultPersona});
      await syncChats(); renderMessages([]);
    } catch(e){busy=false; controls(); notice(e.message); return;}
  }
  aborter=new AbortController(); controls(); notice();
  $("empty").hidden=true; message("user",text); $("prompt").value="";
  const result=message("assistant",""); $("metrics").textContent="Генерация ответа…"; $("metrics").classList.add("generating"); scrollDown();
  let finished=false;
  try {
    const response=await fetch("/api/chats/"+current.id+"/send",{
      method:"POST",headers:{"Content-Type":"application/json","X-HX-Token":token},
      body:JSON.stringify({message:text,model}),signal:aborter.signal
    });
    if(!response.ok)throw new Error((await response.json()).error||"Ошибка генерации");
    const reader=response.body.getReader(), decoder=new TextDecoder();
    let buffer="";
    while(true){
      const {value,done}=await reader.read();
      if(done)break;
      buffer+=decoder.decode(value,{stream:true});
      const lines=buffer.split("\n"); buffer=lines.pop();
      for(const line of lines){
        if(!line)continue;
        const frame=JSON.parse(line);
        if(frame.type==="delta"){result.textContent+=frame.text;scrollDown();}
        else if(frame.type==="error")throw new Error(frame.message);
        else if(frame.type==="done"){
          finished=true;
          $("metrics").classList.remove("generating");\n          $("metrics").textContent=frame.tokens_per_second!==null?frame.tokens_per_second+" токенов/с":hint;
        }
      }
    }
    if(!finished)throw new Error("Поток оборвался");
  } catch(e){
    notice(e.name==="AbortError"?"Генерация остановлена клиентом. Движок может завершать текущий запрос.":e.message);
    $("metrics").textContent=hint;
  } finally{
    aborter?.abort(); aborter=null; busy=false; $("metrics").classList.remove("generating"); controls();
    try { current=await api("/api/chats/"+current.id); renderMessages(current.messages); await syncChats(); }catch(e){notice(e.message);}
    controls(); $("prompt").focus();
  }
}
$("new").onclick=newChat;
$("refresh").onclick=refreshModels;
$("toggle").onclick=()=>$("sidebar").classList.toggle("open");
$("prompt").oninput=controls;
$("prompt").onkeydown=e=>{
  if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault(); if(!$("send").disabled)send();}
};
$("composer").onsubmit=e=>{e.preventDefault();send();};
$("models").onchange=async()=>{
  if(current&&!busy)try{current=await api("/api/chats/"+current.id,"PATCH",{model:$("models").value});await syncChats();}catch(e){notice(e.message);}
  controls();
};
$("settings").onclick=()=>{$("persona").value=current.persona;$("persona-dialog").showModal();};
$("close-settings").onclick=()=>$("persona-dialog").close();
$("default-persona").onclick=()=>$("persona").value=defaultPersona;
$("persona-form").onsubmit=async e=>{
  e.preventDefault();
  try{current=await api("/api/chats/"+current.id,"PATCH",{persona:$("persona").value});$("persona-dialog").close();}
  catch(e){notice(e.message);}
};
(async()=>{
  try{
    const data=await api("/api/bootstrap");
    token=data.token; defaultPersona=data.default_persona; chats=data.chats;
    await refreshModels(); renderMessages([]);
    if(chats.length)await loadChat(chats[0].id);
    controls();
  }catch(e){notice(e.message);}
})();
