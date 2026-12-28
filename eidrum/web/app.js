"use strict";
const $=id=>document.getElementById(id);
let token="", defaultPersona="", defaultPersonaId=null, defaultPersonaName="EIDRUM", personaProfiles=[], selectedPersonaId=null, chats=[], current=null, models=[], online=false, busy=false, aborter=null, pendingFiles=[], recorder=null, recordingChunks=[];
const hint="Enter — отправить · Shift+Enter — новая строка";
function notice(text=""){ $("notice").textContent=text; }
async function api(path,method="GET",body) {
  const options={method,headers:{"X-Eidrum-Token":token}};
  if(method!=="GET") {
    options.headers={"Content-Type":"application/json","X-Eidrum-Token":token};
    options.body=JSON.stringify(body??{});
  }
  const response=await fetch(path,options);
  const data=await response.json();
  if(!response.ok) throw new Error(data.error||"Ошибка сервера");
  return data;
}
let projects=[];
let modelRouting={enabled:false,roles:{fast:"",code:"",deep:"",vision:""}};
let modelCalibration=null, calibrationRequest=0;
const modelRoutingRoles=["fast","code","deep","vision"];
const isVisionModel=name=>/(vl|llava|minicpm-v|moondream|vision)/i.test(name);
function renderModelRoutingButton(){
  $("model-routing-open").textContent="Автомодель: "+(modelRouting.enabled?"вкл.":"выкл.");
}
async function loadModelRouting(){
  modelRouting=await api("/api/model-routing");renderModelRoutingButton();
}
function renderModelRoutingEditor(){
  $("model-routing-enabled").checked=modelRouting.enabled;
  for(const role of modelRoutingRoles){
    const select=$("model-routing-"+role),saved=modelRouting.roles[role]||"";
    select.replaceChildren(new Option(role==="vision"?"Единственная доступная vision-модель":"Основная модель чата",""));
    for(const name of models.filter(name=>isVisionModel(name)===(role==="vision")))select.add(new Option(name,name));
    if(saved&&![...select.options].some(o=>o.value===saved))select.add(new Option(saved+" (недоступна)",saved));
    select.value=saved;
  }
}
const calibrationLabels={fast:"Быстрые реплики",code:"Программирование",deep:"Сложный анализ"};
const calibrationReasons={quality_lead:"Лучший строгий результат",warm_latency_lead:"Заметно быстрее при равной точности",quality_below_threshold:"Точность ниже порога",near_tie:"Разница недостаточна",latency_not_comparable:"Скорость нельзя сравнить",insufficient_comparison:"Недостаточно подходящих моделей"};
function clearCalibrationPreview(){
  calibrationRequest++;modelCalibration=null;
  $("model-calibration-results").replaceChildren();
  $("model-calibration-apply").disabled=true;
  $("model-calibration-preview").disabled=false;
}
function renderDepthCalibration(data,box){
  const names={off:"Без мышления",quick:"Быстро",standard:"Средняя",deep:"Глубоко"};
  const reasons={quality_gain_without_regression:"Точность выросла без потери прежних правильных ответов",no_quality_gain:"Убедительного прироста нет",baseline_invalid:"Базовый тест некорректен",model_identity_changed:"Модель отсутствует или обновлена"};
  const note=document.createElement("p");note.className="memory-help";
  note.textContent="Глубина мышления · "+data.model+". Результат ограничен синтетическими задачами; настройка режима и глубины остаётся ручной.";
  box.append(note);
  for(const role of ["code","deep"]){
    const card=document.createElement("article");card.className="memory-item";
    const suggestion=data.suggestions?.[role],head=document.createElement("strong");
    head.textContent=calibrationLabels[role]+": "+(names[suggestion?.depth]||"Без рекомендации");card.append(head);
    const detail=document.createElement("p");detail.className="memory-help";
    detail.textContent=reasons[suggestion?.reason]||"";card.append(detail);
    for(const [depth,result] of Object.entries(data.evidence?.[role]||{})){
      const line=document.createElement("p");line.className="memory-help";
      line.textContent=(names[depth]||depth)+" · "+result.budget+" ток. · "+result.passed+"/"+result.total+
        " · завершено "+result.complete+"/"+result.total+" · обрывы "+result.truncated+
        (result.median_warm_s!=null?" · прогретая медиана "+result.median_warm_s+" с ("+result.warm_samples+" зам.)":"");
      card.append(line);
    }
    box.append(card);
  }
  $("model-calibration-apply").disabled=true;
}
function renderCalibrationPreview(data){
  const box=$("model-calibration-results");box.replaceChildren();
  if(data.kind==="thinking_depth"){renderDepthCalibration(data,box);return;}
  if(!data.same_host||data.excluded?.length){
    const warning=document.createElement("p");warning.className="memory-help";
    warning.textContent=(!data.same_host?"Отчёт с другого устройства: скорость не учитывается. ":"")+
      (data.excluded?.length?"Исключены отсутствующие или обновлённые модели: "+data.excluded.join(", "):"");
    box.append(warning);
  }
  for(const [role,label] of Object.entries(calibrationLabels)){
    const card=document.createElement("article");card.className="memory-item";
    const head=document.createElement("strong"),suggestion=data.suggestions?.[role];
    head.textContent=label+": "+(suggestion?.model||"Без рекомендации");card.append(head);
    const detail=document.createElement("p");detail.className="memory-help";
    detail.textContent=calibrationReasons[suggestion?.reason]||"";card.append(detail);
    for(const result of data.evidence?.[role]||[]){
      const line=document.createElement("p");line.className="memory-help";
      line.textContent=result.model+" · "+result.passed+"/"+result.total+
        (result.median_warm_s!=null?" · прогретая медиана "+result.median_warm_s+" с ("+result.warm_samples+" зам.)":"")+
        (result.observed_vram_mib!=null?" · VRAM модели "+result.observed_vram_mib+" МиБ":"");
      card.append(line);
    }
    box.append(card);
  }
  $("model-calibration-apply").disabled=!Object.values(data.suggestions||{}).some(item=>item.model);
}
$("model-calibration-file").onchange=clearCalibrationPreview;
$("model-calibration-preview").onclick=async()=>{
  const file=$("model-calibration-file").files?.[0];
  clearCalibrationPreview();
  if(!file||file.size>2_000_000){$("model-routing-status").textContent="Выбери JSON-отчёт размером до 2 МБ.";return;}
  const request=calibrationRequest;
  $("model-calibration-preview").disabled=true;$("model-routing-status").textContent="Сверяю версии моделей…";
  try{
    const data=await api("/api/model-routing/recommend","POST",{report:await file.text()});
    if(request!==calibrationRequest)return;
    modelCalibration=data;renderCalibrationPreview(data);
    $("model-routing-status").textContent="Предварительный подбор. Настройки не изменены.";
  }catch(e){if(request===calibrationRequest)$("model-routing-status").textContent=e.message;}
  finally{if(request===calibrationRequest)$("model-calibration-preview").disabled=false;}
};
$("model-calibration-apply").onclick=()=>{
  if(!modelCalibration||modelCalibration.kind==="thinking_depth")return;
  for(const role of Object.keys(calibrationLabels)){
    const model=modelCalibration.suggestions?.[role]?.model;if(!model)continue;
    const select=$("model-routing-"+role);
    if(![...select.options].some(option=>option.value===model))select.add(new Option(model,model));
    select.value=model;
  }
  $("model-routing-status").textContent="Рекомендации подставлены. Проверь роли и нажми «Сохранить».";
};
$("model-routing-open").onclick=async()=>{
  clearCalibrationPreview();$("model-calibration-file").value="";
  $("model-routing-status").textContent="";$("model-routing-save").disabled=true;
  $("model-routing-dialog").showModal();
  try{await loadModelRouting();renderModelRoutingEditor();$("model-routing-save").disabled=false;}
  catch(e){$("model-routing-status").textContent=e.message;}
};
$("model-routing-close").onclick=()=>$("model-routing-dialog").close();
$("model-routing-dialog").addEventListener("close",clearCalibrationPreview);
$("model-routing-save").onclick=async()=>{
  const button=$("model-routing-save");button.disabled=true;
  try{
    const roles=Object.fromEntries(modelRoutingRoles.map(role=>[role,$("model-routing-"+role).value]));
    modelRouting=await api("/api/model-routing","PUT",{enabled:$("model-routing-enabled").checked,roles});
    renderModelRoutingButton();$("model-routing-dialog").close();
  }catch(e){$("model-routing-status").textContent=e.message;}
  finally{button.disabled=false;}
};
const projectValue=id=>id==null?"none":String(id);
const projectName=id=>id==null?"Без проекта":(projects.find(p=>p.id===id)?.name||("Проект #"+id));
const projectId=value=>value==="none"||value==="all"||!value?null:Number(value);
const selectedProject=()=>projectId($("project-filter").value);
const activeProject=()=>current?current.project_id??null:selectedProject();
const projectQuery=id=>"?project_id="+encodeURIComponent(projectValue(id));
function projectOptions(select,{all=false,none=true,archived=true,newOption=false}={}){
  const before=select.value;
  select.replaceChildren();
  if(newOption)select.add(new Option("Новый проект","new"));
  if(all)select.add(new Option("Все проекты","all"));
  if(none)select.add(new Option("Без проекта","none"));
  for(const p of projects)if(archived||p.archived_at==null)
    select.add(new Option(p.name+(p.archived_at!=null?" (архив)":""),String(p.id)));
  if([...select.options].some(o=>o.value===before))select.value=before;
}
function syncProjectOptions(){
  projectOptions($("project-filter"),{all:true});
  $("project-filter").options[0].textContent="Все чаты (новый без проекта)";
  projectOptions($("memory-project"),{all:true});
}
function alignProjectFilter(){
  if(current&&$("project-filter").value!=="all"&&$("project-filter").value!==projectValue(current.project_id))$("project-filter").value=projectValue(current.project_id);
}
function drawActiveProject(){
  const p=projects.find(item=>item.id===activeProject());
  $("active-project").textContent=(current?"Текущий чат: ":"Новый чат: ")+projectName(activeProject())+(p?.archived_at!=null?" (архив)":"");
}
function editProject(id){
  const p=projects.find(item=>String(item.id)===id);
  $("project-name").value=p?.name||"";
  $("project-description").value=p?.description||"";
  $("project-instructions").value=p?.instructions||"";
  $("project-counts").textContent=p?("Чатов: "+p.chat_count+" · Фактов: "+p.fact_count+" · Открытых задач: "+p.open_tasks):"";
  $("project-archive").disabled=!p;
  $("project-archive").textContent=p?.archived_at!=null?"Восстановить":"В архив";
  $("project-move").disabled=busy||!current||!p||p.archived_at!=null||current.project_id===p.id;
  $("project-unassign").disabled=busy||!current||current.project_id==null;
  $("project-current-chat").textContent=current?(current.title+" · "+projectName(current.project_id)):"Сначала открой чат.";
}
$("projects-open").onclick=async()=>{
  try{
    await syncChats();projectOptions($("project-editor"),{newOption:true,none:false});
    $("project-editor").value=activeProject()!=null?String(activeProject()):"new";
    editProject($("project-editor").value);$("projects-status").textContent="";$("projects-dialog").showModal();
  }catch(e){notice(e.message);}
};
$("projects-close").onclick=()=>$("projects-dialog").close();
$("project-editor").onchange=()=>editProject($("project-editor").value);
$("project-save").onclick=async()=>{
  const id=$("project-editor").value;
  try{
    const p=await api("/api/projects"+(id==="new"?"":"/"+id),id==="new"?"POST":"PATCH",{name:$("project-name").value,description:$("project-description").value,instructions:$("project-instructions").value});
    await syncChats();projectOptions($("project-editor"),{newOption:true,none:false});$("project-editor").value=String(p.id);
    if(id==="new")$("project-filter").value=String(p.id);
    editProject(String(p.id));controls();$("projects-status").textContent="Проект сохранён.";
  }catch(e){$("projects-status").textContent=e.message;}
};
$("project-archive").onclick=async()=>{
  const p=projects.find(item=>String(item.id)===$("project-editor").value);if(!p)return;
  const archive=p.archived_at==null;
  if(!confirm(archive?"Архивировать проект? Старые чаты и память сохранятся, новые чаты и планы создавать нельзя.":"Восстановить проект?"))return;
  try{
    await api("/api/projects/"+p.id+"/"+(archive?"archive":"restore"),"POST",{confirm:true});
    await syncChats();projectOptions($("project-editor"),{newOption:true,none:false});$("project-editor").value=String(p.id);editProject(String(p.id));controls();
  }catch(e){$("projects-status").textContent=e.message;}
};
async function moveCurrentProject(id){
  if(!current||busy)return;
  if(!confirm("Перенести всю историю чата в «"+projectName(id)+"»? Сохранённые факты, планы и файлы останутся в прежних проектах."))return;
  try{
    current=await api("/api/chats/"+current.id+"/project","POST",{confirm:true,project_id:id});
    $("project-filter").value=projectValue(id);await syncChats();renderMessages(current.messages);controls();editProject($("project-editor").value);
    $("projects-status").textContent="Чат перенесён.";
  }catch(e){$("projects-status").textContent=e.message;}
}
$("project-move").onclick=()=>moveCurrentProject(Number($("project-editor").value));
$("project-unassign").onclick=()=>moveCurrentProject(null);
$("project-filter").onchange=()=>{controls();searchHistory($("history-search").value);};
function projectMoveControl(item,endpoint,status,refresh,warning){
  const group=document.createElement("div");group.className="memory-actions";
  const select=document.createElement("select");select.setAttribute("aria-label","Проект назначения");
  projectOptions(select,{archived:false});select.value=projectValue(item.project_id);
  if(!select.value)select.selectedIndex=0;
  const btn=document.createElement("button");btn.type="button";btn.textContent="Перенести";
  btn.onclick=async()=>{
    const target=projectId(select.value);
    if(target===(item.project_id??null))return;
    if(!confirm(warning+" Перенести в «"+projectName(target)+"»?"))return;
    try{await api(endpoint,"POST",{confirm:true,project_id:target});await refresh();}catch(e){status(e.message);}
  };
  group.append(select,btn);return group;
}
$("thinking-mode").onchange=()=>{$("thinking-depth").disabled=busy||$("thinking-mode").value==="off";};
function shuntState(state){ try{globalThis.EidrumShunt?.setState(state);}catch(_){} }
function shuntFrame(frame){ try{globalThis.EidrumShunt?.frame(frame);}catch(_){} }
function syncShunt(){
  try{const mascot=globalThis.EidrumShunt;if(!mascot)return;const profile=current||selectedNewCharacter();
    const name=String(profile?.persona_name??profile?.name??"").trim().toLowerCase();
    const id=profile?.persona_profile_id??profile?.id;
    const active=!!profile&&(name==="шунт"||name==="shunt"||(!name&&defaultPersonaId!=null&&String(id)===String(defaultPersonaId)));
    mascot.sync({active,online:online&&models.length>0,busy});
  }catch(_){}
}
function controls(){
  $("project-filter").disabled=busy;
  $("new").disabled=busy||projects.some(p=>p.id===selectedProject()&&p.archived_at!=null);
  $("projects-open").disabled=busy||!token;
  drawActiveProject();
  $("attach").disabled=busy||!online||!models.length;
  $("voice-record").disabled=busy;
  $("settings").disabled=busy||!token;
  $("settings").textContent=current?.persona_name||selectedNewCharacter()?.name||defaultPersonaName;
  $("memory-open").title="Режим памяти чата: "+memoryModeLabel(current?.memory_mode||selectedNewCharacter()?.memory_mode||"shared");
  $("new-character").disabled=busy||!personaProfiles.length;
  $("models").disabled=busy||!models.length;
  $("review-mode").disabled=busy;
  $("thinking-mode").disabled=busy;
  $("thinking-depth").disabled=busy||$("thinking-mode").value==="off";
  $("route-mode").disabled=busy;
  $("model-routing-open").disabled=busy||!token;
  $("grounding-mode").disabled=busy;
  $("prompt").disabled=busy||!online||!models.length;
  $("send").disabled=!busy&&(!online||!models.length||(!$("prompt").value.trim()&&!pendingFiles.length));
  $("send").textContent=busy?"■":"↑";
  $("send").setAttribute("aria-label",busy?"Остановить вывод":"Отправить");
  $("send").title=busy?"Остановить вывод ответа":"Отправить сообщение";
  $("refresh").disabled=busy;
  renderChats();
  syncShunt();
}
function renderChats(){
  $("chats").replaceChildren();
  for(const chat of chats){
    const filter=$("project-filter").value;
    if(filter!=="all"&&projectValue(chat.project_id)!==filter)continue;
    const row=document.createElement("div");
    row.className="chat-entry"+(current?.id===chat.id?" active":"");
    const link=document.createElement("button");
    link.className="chat-link"; link.textContent=chat.title; link.title=chat.title+" · "+projectName(chat.project_id);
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
function appendInline(parent, source){
  const pattern=/(\*\*[^*]+\*\*|~~[^~]+~~|(?<!\*)\*[^*\n]+\*(?!\*)|\x60[^\x60\n]+\x60|\[[^\]]+\]\(https?:\/\/[^)\s]+\))/g;
  let last=0, match;
  while((match=pattern.exec(source))){
    if(match.index>last)parent.append(document.createTextNode(source.slice(last,match.index)));
    const token=match[0]; let node;
    if(token.startsWith("**")){node=document.createElement("strong");node.textContent=token.slice(2,-2);}
    else if(token.startsWith("~~")){node=document.createElement("del");node.textContent=token.slice(2,-2);}
    else if(token.startsWith("*")){node=document.createElement("em");node.textContent=token.slice(1,-1);}
    else if(token.charCodeAt(0)===96){node=document.createElement("code");node.className="inline-code";node.textContent=token.slice(1,-1);}
    else{
      const parts=token.match(/^\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)$/);
      node=document.createElement("a");node.textContent=parts[1];node.href=parts[2];node.target="_blank";node.rel="noopener noreferrer";
    }
    parent.append(node);last=pattern.lastIndex;
  }
  if(last<source.length)parent.append(document.createTextNode(source.slice(last)));
}
function highlightedCode(source, language){
  const code=document.createElement("code");code.className="language-"+(language||"text");
  const pattern=/(\/\/[^\n]*|#[^\n]*|\/\*[\s\S]*?\*\/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\x60(?:\\.|[^\x60\\])*\x60|\b(?:const|let|var|function|return|if|else|for|while|class|new|import|from|as|async|await|def|print|True|False|None|and|or|not|in|is|pass|try|except|finally|with|lambda|yield|public|private|static|void|int|string|bool|null|true|false)\b|\b\d+(?:\.\d+)?\b)/g;
  let last=0,match;
  while((match=pattern.exec(source))){
    if(match.index>last)code.append(document.createTextNode(source.slice(last,match.index)));
    const span=document.createElement("span"), token=match[0];
    span.className=/^(\/\/|#|\/\*)/.test(token)?"tok-comment":/^["'\x60]/.test(token)?"tok-string":/^\d/.test(token)?"tok-number":"tok-keyword";
    span.textContent=token;code.append(span);last=pattern.lastIndex;
  }
  if(last<source.length)code.append(document.createTextNode(source.slice(last)));
  return code;
}
function renderMarkdown(target, source){
  const lines=source.replace(/\r\n?/g,"\n").split("\n");
  let paragraph=[],list=null,quote=[];
  const flushParagraph=()=>{if(!paragraph.length)return;const p=document.createElement("p");appendInline(p,paragraph.join(" "));target.append(p);paragraph=[];};
  const flushList=()=>{if(list){target.append(list);list=null;}};
  const flushQuote=()=>{if(quote.length){const b=document.createElement("blockquote"),p=document.createElement("p");appendInline(p,quote.join(" "));b.append(p);target.append(b);quote=[];}};
  for(let i=0;i<lines.length;i++){
    const line=lines[i],fence=line.match(/^\s*\x60{3}([\w.+-]*)\s*$/);
    if(fence){
      flushParagraph();flushList();flushQuote();const codeLines=[];i++;
      while(i<lines.length&&!/^\s*\x60{3}\s*$/.test(lines[i]))codeLines.push(lines[i++]);
      const wrap=document.createElement("div");wrap.className="code-block";
      const head=document.createElement("div");head.className="code-head";
      const lang=document.createElement("span");lang.textContent=fence[1]||"code";
      const copy=document.createElement("button");copy.className="copy-code";copy.type="button";copy.textContent="Копировать";
      const raw=codeLines.join("\n");
      copy.onclick=async()=>{try{await navigator.clipboard.writeText(raw);copy.textContent="Скопировано";setTimeout(()=>copy.textContent="Копировать",1300);}catch(e){notice("Не удалось скопировать код: "+e.message);}};
      head.append(lang,copy);const pre=document.createElement("pre");pre.append(highlightedCode(raw,fence[1]));wrap.append(head,pre);target.append(wrap);continue;
    }
    if(!line.trim()){flushParagraph();flushList();flushQuote();continue;}
    const heading=line.match(/^(#{1,4})\s+(.+)$/);
    if(heading){flushParagraph();flushList();flushQuote();const h=document.createElement("h"+heading[1].length);appendInline(h,heading[2]);target.append(h);continue;}
    if(/^(\*\s*\*\s*\*|-{3,}|_{3,})$/.test(line.trim())){flushParagraph();flushList();flushQuote();target.append(document.createElement("hr"));continue;}
    const q=line.match(/^>\s?(.*)$/);
    if(q){flushParagraph();flushList();quote.push(q[1]);continue;}else flushQuote();
    const item=line.match(/^\s*([-*+]|\d+\.)\s+(.+)$/);
    if(item){flushParagraph();if(!list)list=document.createElement(/^\d/.test(item[1])?"ol":"ul");const li=document.createElement("li");appendInline(li,item[2]);list.append(li);continue;}else flushList();
    paragraph.push(line);
  }
  flushParagraph();flushList();flushQuote();
}
function message(role,content,personaName=null){
  const node=document.createElement("article");
  node.className="message "+role;
  const head=document.createElement("div");head.className="message-head";
  const label=document.createElement("div");
  label.className="message-role";label.textContent=role==="user"?"Ты":role==="tool"?"Локальный инструмент":(personaName||current?.persona_name||defaultPersonaName);
  head.append(label);
  if(role==="assistant"){
    const speak=document.createElement("button");speak.type="button";speak.className="speak-message";speak.textContent="Озвучить";
    speak.onclick=()=>{
      if(!("speechSynthesis" in window)){notice("Системный синтез речи недоступен.");return;}
      speechSynthesis.cancel();
      const utterance=new SpeechSynthesisUtterance(content);
      utterance.lang="ru-RU";utterance.rate=1;
      const voice=speechSynthesis.getVoices().find(item=>item.lang.toLowerCase().startsWith("ru"));
      if(voice)utterance.voice=voice;
      speechSynthesis.speak(utterance);
    };
    head.append(speak);
  }
  const text=document.createElement("div");text.className="message-content";
  if(role==="assistant")renderMarkdown(text,content);
  else if(role==="tool"){
    try{
      const event=JSON.parse(content);
      if(event&&typeof event==="object"&&typeof event.tool==="string"){
        const details=document.createElement("details");details.className="tool-event";
        const summary=document.createElement("summary");summary.textContent="Инструмент: "+event.tool;
        details.append(summary);
        for(const [name,value] of [["Аргументы",event.arguments],["Результат",event.result]]){
          const section=document.createElement("section");section.className="tool-event-section";
          const title=document.createElement("div");title.className="tool-event-label";title.textContent=name;
          const pre=document.createElement("pre");pre.textContent=JSON.stringify(value??{},null,2);
          section.append(title,pre);details.append(section);
        }
        text.append(details);
      }else text.textContent=content;
    }catch(e){text.textContent=content;}
  }else text.textContent=content;
  node.append(head,text);$("messages").append(node);return text;
}
function scrollDown(){ $("conversation").scrollTop=$("conversation").scrollHeight; }
function routeLabel(route){
  let name=({fast:"Быстрый ответ",memory:"Поиск в памяти",review:"Углублённая проверка",tool:"Локальный инструмент",calculate:"Точный расчёт",reasoning:"Символьное решение",formalize:"Формализация задачи",unavailable:"Нет актуального источника",agent:"Агент"})[route?.kind]||"";
  if(route?.dialogue_focus)name=({fact:"Фактический вопрос",correction:"Исправление ответа",creative:"Творческий ответ",reaction:"Реплика диалога",ack:"Подтверждённое предложение",clarify:"Уточнение",selection:"Выбранный вариант",decline:"Отказ от предложения",followup:"Продолжение реплики",creative_repeat:"Новая шутка"})[route.dialogue_focus]||name;
  if(route?.contextual_reasoning)name=({amend:"Пересчёт условий",recheck:"Точная перепроверка",clarify:"Уточнение условий"}[route.contextual_reasoning.operation]||name);
  if(route?.checkpoint_extract)name="Код из памяти · дословно";
  if(route?.kind==="source_lookup")name=({field_found:"Точное поле записи",field_missing:"Поле не указано",field_conflict:"Противоречивые значения",text_found:"Дословное извлечение из текста",text_unknown:"Источник не даёт однозначного ответа",text_unverified:"Цитата не подтверждена",text_error:"Сбой извлечения",source_invalid:"Некорректный блок источника"})[route?.source_lookup?.status]||"Только текущий источник";
  if(route?.generation_guard?.status)name=[name,({repetition:"Зацикливание остановлено",truncated:"Ответ неполный (лимит)"})[route.generation_guard.status]].filter(Boolean).join(" · ");
  if(route?.execution_contract?.output_format_normalized)name=[name,"формат уточнён"].filter(Boolean).join(" · ");
  if(route?.kind==="formalize"){
    if(route.plan_status==="fallback")name="План отклонён · обычный ответ";
    if(route.plan_status==="calculated")name="Расчёт по плану модели";
  }
  if(route?.tool_status==="error")name=[name,"ошибка инструмента"].filter(Boolean).join(" · ");
  const selection=route?.model_selection;
  if(selection){
    const role=({fast:"быстрая",code:"код",deep:"анализ",vision:"изображение",base:"основная"})[selection.role]||"";
    const note=({base_already_loaded:"основная уже прогрета",specialist_unavailable:"специалист недоступен",persona_pinned:"модель персонажа закреплена",residency_unknown:"нет сведений о загрузке"})[selection.reason]||"";
    const model=selection.selected_model?selection.selected_model+(role?" ("+role+")":""):"Без модели";
    name=[name,model,note].filter(Boolean).join(" · ");
  }
  const thought=route?.thinking;
  if(thought){
    if(thought.enabled&&route.kind==="review")name=name.replace("Углублённая проверка","Сложный запрос");
    const status=({pending:"Мышление",completed:thought.observed?"Мышление завершено":"Мышление не наблюдалось",fallback:"Мышление: обычный ответ после сбоя",fallback_truncated:"Мышление: обычный ответ неполный",fallback_failed:"Мышление: обычный ответ не завершён",truncated:"Мышление: ответ неполный (лимит)",interrupted:"Мышление: поток прерван"})[thought.status];
    const skipped=({unsupported:"Мышление не поддерживается",capability_unknown:"Поддержка мышления неизвестна",explicit_review:"Приоритет самопроверки",attachment_or_vision:"Мышление пропущено для вложений",special_route:"Мышление пропущено для специального маршрута"})[thought.reason];
    const depth=thought.enabled&&thought.budget?[({quick:"Быстро",standard:"Средняя",deep:"Глубоко"})[thought.depth],"лимит "+thought.budget+" ток."].filter(Boolean).join(" · "):"";
    name=[name,thought.enabled?status:skipped,depth].filter(Boolean).join(" · ");
  }
  return name;
}
function reviewLabel(review){
  if(review?.method==="symbolic")return ({passed:"Локальная проверка: ответ совпал",revised:"Локальная проверка: ответ исправлен"})[review.status]||"";
  return ({passed:"Самопроверка: замечаний нет",revised:"Самопроверка: исправлено и повторно проверено",uncertain:"Самопроверка: остались сомнения",failed:"Самопроверка не удалась",skipped:"Самопроверка пропущена"})[review?.status]||"";
}
const groundingKinds={user:"Сообщено пользователем",assistant:"Архив ответа ИИ · не подтверждён",archive:"Архивная цитата · не подтверждена",fact:"Сохранённая запись",historical:"Историческая версия",retired:"Отменённая запись",document:"Фрагмент документа",attachment:"Переданные вложения",relationship:"Связь · не доказательство",task:"Состояние задачи",tool:"Вызов инструмента",tool_error:"Ошибка инструмента"};
const groundingActions={tests:"Запуск тестов",web:"Проверка интернета",git:"Публикация в репозитории",system:"Проверка компьютера",file_read:"Чтение файла",file_write:"Запись файла"};
function groundingLabel(value){
  return ({warning:"Есть замечания к достоверности",references_present:"Источники ответа",weak_sources:"Только непроверенные источники",source_extracted:"Извлечено из текущего источника",source_unresolved:"Ответ не установлен по источнику",uncited:"Ответ не сослался на доступные источники",no_sources:"Источников нет",incomplete:"Проверка ссылок не завершена",deterministic:"Локальный результат",conditional_result:"Арифметика проверена · интерпретация не подтверждена",formalization_unverified:"Автоматический расчёт не подтверждён",source_unavailable:"Нет актуального источника"})[value?.status]||"";
}
function appendGrounding(parent,value){
  if(!groundingLabel(value))return;
  const detail=document.createElement("details");detail.className="grounding-details";
  detail.open=["warning","weak_sources","source_unresolved","uncited","no_sources","conditional_result","formalization_unverified"].includes(value.status);
  const title=document.createElement("summary");title.textContent=groundingLabel(value)+(value.sources?.length?" · "+value.sources.length:"");
  detail.append(title);
  const note=document.createElement("p");note.className="memory-help";
  note.textContent=value.status==="conditional_result"?"Исходные числа и операции проверены вычислителем. Выбор операций сделан моделью и может не соответствовать задаче.":value.status==="formalization_unverified"?"План вычислений не прошёл проверку; показан обычный ответ модели без автоматического подтверждения.":value.status==="source_extracted"?"Значение найдено в пользовательском фрагменте дословно; это не подтверждает истинность исходных данных.":value.status==="source_unresolved"?"Недостаточно однозначных данных или не удалось подтвердить дословную цитату.":value.status==="weak_sources"?"Ответ ссылается только на неподтверждённые или исторические данные; это может быть пересказом, но не проверкой факта.":"Метки указывают на реально переданные фрагменты, но не гарантируют истинность вывода.";
  detail.append(note);
  if(value.invalid?.length){
    const p=document.createElement("p");p.className="memory-help";p.textContent="Невыданные метки: "+value.invalid.join(", ");detail.append(p);
  }
  for(const url of value.unverified_links||[]){
    const p=document.createElement("p");p.className="memory-help";p.textContent="URL отсутствует в переданных источниках: "+url;detail.append(p);
  }
  for(const name of value.action_warnings||[]){
    const p=document.createElement("p");p.className="memory-help";p.textContent=(groundingActions[name]||name)+": нет соответствующего успешного вызова в этом ответе.";detail.append(p);
  }
  const audit=value.claim_audit;
  if(audit){
    if(audit.checked||audit.skipped_truncated||audit.limited){
      const p=document.createElement("p");p.className="memory-help";
      p.textContent="Сверка точных значений и цитат: "+audit.matched+" из "+audit.checked+" совпали. Совпадение не доказывает истинность вывода."
        +(audit.skipped_truncated?" Пропущено из-за усечения: "+audit.skipped_truncated+".":"")+(audit.limited?" Достигнут лимит проверки.":"");
      detail.append(p);
    }
    for(const issue of audit.issues||[]){
      const p=document.createElement("p");p.className="memory-help";
      p.textContent=(issue.kind==="metric"?"Не совпадает с текущим показанием: ":"Не найдено в указанном фрагменте: ")+issue.value+" "+issue.sources.map(id=>"["+id+"]").join(" ");
      detail.append(p);
    }
    if(audit.weak_only_sources?.length){
      const p=document.createElement("p");p.className="memory-help";
      p.textContent="Есть утверждения со ссылками только на архивные, исторические, отменённые, предположительные данные или ошибки инструментов: "+audit.weak_only_sources.join(", ")+".";
      detail.append(p);
    }
  }
  for(const source of value.sources||[]){
    const row=document.createElement("div");row.className="grounding-source";
    const type=document.createElement("strong");type.textContent="["+source.id+"] "+(groundingKinds[source.kind]||source.kind)+" · "+source.label;
    const quote=document.createElement("p");quote.className="memory-help";quote.textContent=source.preview||"";
    row.append(type,quote);
    if(source.document_id||source.chat_id&&source.message_id||source.fact_id){
      const button=document.createElement("button");button.type="button";button.className="secondary";button.textContent="Открыть источник";
      if(source.document_id)button.onclick=()=>openDocuments("#"+source.document_id,true);
      else if(source.chat_id&&source.message_id)button.onclick=()=>openSummarySource(source.chat_id,source.message_id);
      else {
        button.textContent="История факта";
        const history=document.createElement("div");history.hidden=true;row.append(history);
        button.onclick=async()=>{
          if(!history.hidden){history.hidden=true;return;}
          try{
            const data=await api("/api/memory/"+source.fact_id+"/history");history.replaceChildren();
            const versions=[data.current,...(data.versions||[])].filter(Boolean).slice(0,12);
            for(const version of versions){
              const p=document.createElement("p");p.className="memory-help";
              const timestamp=version.valid_from?new Date(version.valid_from*1000).toLocaleString("ru-RU"):"";
              p.textContent=(timestamp?timestamp+" · ":"")+version.content;history.append(p);
            }
          }catch(e){history.textContent="Источник недоступен: "+e.message;}
          history.hidden=false;
        };
      }
      row.append(button);
    }
    detail.append(row);
  }
  parent.append(detail);
}
function appendLogicProof(parent,proof){
  if(!proof||!Array.isArray(proof.steps)||!proof.steps.length)return;
  const detail=document.createElement("details");detail.className="grounding-details";
  detail.open=proof.status==="inconsistent";
  const title=document.createElement("summary");
  title.textContent=proof.status==="inconsistent"?"Логическая проверка · противоречие":"Логическая проверка";
  detail.append(title);
  const note=document.createElement("p");note.className="memory-help";
  note.textContent="Вывод по явно заданным условиям, не проверка фактов о мире.";
  detail.append(note);
  for(const step of proof.steps){
    if(typeof step!=="string")continue;
    const p=document.createElement("p");p.className="memory-help";p.textContent=step;detail.append(p);
  }
  parent.append(detail);
}
function renderMessages(messages){
  $("messages").replaceChildren();
  $("empty").hidden=messages.length>0;
  $("empty").querySelector("p").textContent=online&&models.length?"Выбери локальную модель и начни диалог.":"Запусти Ollama и установи модель, затем обнови список.";
  for(const m of messages){
    const labels=m.attachment_names?.length?"\n\nВложения: "+m.attachment_names.join(", "):"";
    const content=message(m.role,m.content+labels,m.persona_name);
    if(m.role==="user"||m.role==="assistant")content.parentElement.dataset.messageId=String(m.id);
    if(routeLabel(m.routing_result)){
      const info=document.createElement("p");info.className="memory-help";
      info.textContent=routeLabel(m.routing_result);
      content.parentElement.append(info);
    }
    if(reviewLabel(m.review_result)){
      const info=document.createElement("p");info.className="memory-help";
      info.textContent=reviewLabel(m.review_result)+(m.review_result.reason?" · "+m.review_result.reason:"")+(m.review_result.method==="symbolic"?" (точный вычислитель)":m.review_result.passes===0?"":" (та же модель, без внешней проверки)");
      content.parentElement.append(info);
    }
    appendLogicProof(content.parentElement,m.routing_result?.logic_proof);
    appendGrounding(content.parentElement,m.grounding_result);
    if(m.memory_conflicts?.length){
      const refs=document.createElement("div");refs.className="document-references";
      for(const conflict of m.memory_conflicts){
        const group=document.createElement("div");group.className="memory-conflict";
        const title=document.createElement("strong");title.textContent="Возможное устаревшее упоминание · "+conflict.key;
        const values=document.createElement("p");values.className="memory-help";
        values.textContent="Прежнее: "+conflict.old+" · Действующее на момент ответа: "+conflict.current;
        group.append(title,values);
        const buttons=document.createElement("div");buttons.className="memory-actions";
        for(const source of conflict.sources||[]){
          const button=document.createElement("button");button.type="button";button.className="secondary";
          button.textContent=source.label;
          if(source.chat_id&&source.message_id)button.onclick=()=>openSummarySource(source.chat_id,source.message_id);
          else if(source.document_id)button.onclick=()=>openDocuments("#"+source.document_id,true);
          else continue;
          buttons.append(button);
        }
        group.append(buttons);refs.append(group);
      }
      content.parentElement.append(refs);
    }
    if(m.recall_links?.length){
      const refs=document.createElement("div");refs.className="document-references";
      for(const path of m.recall_links){
        const group=document.createElement("div");group.className="recall-link";
        const label=document.createElement("span");label.className="memory-help";
        label.textContent="Совпадение: "+path.anchor;
        group.append(label);
        if(path.source_kind==="message"&&path.source_chat_id){
          const source=document.createElement("button");source.type="button";source.className="secondary";
          source.textContent="Источник #"+path.source_id;
          source.onclick=()=>openSummarySource(path.source_chat_id,path.source_id);
          group.append(source);
        }else{
          const source=document.createElement("span");source.className="memory-help";source.textContent="Факт #"+path.source_id;
          group.append(source);
        }
        const target=document.createElement("button");target.type="button";target.className="secondary";
        target.textContent="Связанная запись #"+path.message_id;
        target.onclick=()=>openSummarySource(path.chat_id,path.message_id);
        group.append(target);refs.append(group);
      }
      content.parentElement.append(refs);
    }
    if(m.episode_sources?.length){
      const refs=document.createElement("div");refs.className="document-references";
      const kinds={decision:"Решение",action:"Действие",failure:"Сбой",outcome:"Результат",next_step:"Намеченный шаг",blocker:"Блокер",context:"Последующая реплика"};
      for(const source of m.episode_sources){
        const button=document.createElement("button");button.type="button";button.className="secondary";
        button.textContent=(kinds[source.kind]||"Эпизод")+" · #"+source.message_id+(source.related_decision_id?(source.relation==="cross_chat_anchor_candidate"?" (общий маркер: "+source.anchor+", #"+source.related_decision_id+")":" (возможно, после #"+source.related_decision_id+")"):"");
        button.onclick=()=>openSummarySource(source.chat_id,source.message_id);
        refs.append(button);
      }
      content.parentElement.append(refs);
    }
    if(m.summary_sources?.length){
      const refs=document.createElement("div");refs.className="document-references";
      for(const source of m.summary_sources){
        const button=document.createElement("button");button.type="button";button.className="secondary";
        button.textContent="Из конспекта · #"+source.message_id;
        button.onclick=()=>openSummarySource(source.chat_id,source.message_id);
        refs.append(button);
      }
      content.parentElement.append(refs);
    }
    if(m.document_sources?.length){
      const refs=document.createElement("div");refs.className="document-references";
      for(const source of m.document_sources){
        const button=document.createElement("button");button.type="button";button.className="secondary";
        button.textContent="Документ #"+source.id+" · "+source.filename;
        button.onclick=()=>openDocuments("#"+source.id,true);
        refs.append(button);
      }
      content.parentElement.append(refs);
    }
  }
  scrollDown();
}
async function syncChats(){
  const data=await api("/api/bootstrap"); chats=data.chats; projects=data.projects||[];syncProjectOptions();renderChats();drawActiveProject();
}
function populateModels(){
  const preferred=current?.model||(models.includes("huihui_ai/qwen3-abliterated:8b")?"huihui_ai/qwen3-abliterated:8b":$("models").value);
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
    current=await api("/api/chats/"+id); alignProjectFilter();notice(); populateModels();
    renderMessages(current.messages); controls(); $("sidebar").classList.remove("open");
    $("metrics").textContent=hint;
  } catch(e){notice(e.message);}
}
async function openSummarySource(chatId,messageId){
  if(busy)return;
  for(const id of ["summaries-dialog","memory-dialog","documents-dialog"])if($(id).open)$(id).close();
  if(current?.id!==chatId)await loadChat(chatId);
  if(current?.id!==chatId){notice("Исходный чат недоступен.");return;}
  const node=[...$("messages").querySelectorAll("[data-message-id]")].find(el=>el.dataset.messageId===String(messageId));
  if(!node){notice("Исходная запись удалена или недоступна.");return;}
  node.scrollIntoView({block:"center",behavior:"smooth"});node.classList.add("source-highlight");
  setTimeout(()=>node.classList.remove("source-highlight"),1800);
}
function selectedNewCharacter(){
  return personaProfiles.find(item=>item.id===Number($("new-character").value))
    ||personaProfiles.find(item=>item.id===defaultPersonaId)||null;
}
function characterModel(profile, fallback){
  return profile?.model&&models.includes(profile.model)?profile.model:fallback;
}
async function newChat(profile=selectedNewCharacter()){
  if(busy)return;
  try {
    const preferred=characterModel(profile,models.includes("huihui_ai/qwen3-abliterated:8b")?"huihui_ai/qwen3-abliterated:8b":$("models").value);
    current=await api("/api/chats","POST",{model:preferred,project_id:selectedProject(),...(profile?{persona_profile_id:profile.id}:{})});
    populateModels();await syncChats(); renderMessages([]); notice(); controls();
    $("sidebar").classList.remove("open"); $("prompt").focus(); $("metrics").textContent=hint;
  } catch(e){notice(e.message);}
}
async function send(){
  if(busy){aborter?.abort();return;}
  const text=$("prompt").value.trim(); let model=$("models").value;
  const newProfile=!current?selectedNewCharacter():null;
  if(newProfile)model=characterModel(newProfile,model);
  if((!text&&!pendingFiles.length)||!model||!online)return;
  let modelPolicy=modelRouting.enabled?"auto":"fixed";
  if(pendingFiles.some(file=>file.type.startsWith("image/"))&&!isVisionModel(model)){
    if(["manual","agent"].includes($("route-mode").value)){
      notice("В ручном режиме и режиме агента выбери vision-модель явно.");shuntState("error");return;
    }
    if(!models.some(isVisionModel)){notice("Установи локальную vision-модель, например qwen2.5vl:3b.");shuntState("error");return;}
    // Route the actual image temporarily. Never overwrite the chat's text model.
    modelPolicy="auto";
  }
  busy=true; controls(); shuntState("thinking");
  if(!current){
    try{
      current=await api("/api/chats","POST",{model,project_id:selectedProject(),...(newProfile?{persona_profile_id:newProfile.id}:{})});
      populateModels();await syncChats(); renderMessages([]);
    } catch(e){busy=false; controls(); notice(e.message);shuntState("error"); return;}
  }
  aborter=new AbortController(); controls(); notice();
  const uploaded=[];
  if(pendingFiles.length)shuntState("working");
  try{
    for(const file of pendingFiles){
      const dataUrl=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(",")[1]);reader.onerror=()=>reject(new Error("Не удалось прочитать файл"));reader.readAsDataURL(file);});
      const result=await api("/api/chats/"+current.id+"/attachments","POST",{filename:file.name,data:dataUrl});
      uploaded.push(result.id);
    }
  }catch(e){busy=false;aborter=null;controls();notice(e.message);shuntState(e.name==="AbortError"?"cancelled":"error");return;}
  shuntState("thinking");
  const attachmentLabel=pendingFiles.length?"\n\nВложения: "+pendingFiles.map(file=>file.name).join(", "):"";
  pendingFiles=[];renderPendingFiles();
  $("empty").hidden=true; message("user",text+attachmentLabel); $("prompt").value="";
  const result=message("assistant",""); $("metrics").textContent="Генерация ответа…"; $("metrics").classList.add("generating"); scrollDown();
  let finished=false;
  try {
    const response=await fetch("/api/chats/"+current.id+"/send",{
      method:"POST",headers:{"Content-Type":"application/json","X-Eidrum-Token":token},
      body:JSON.stringify({message:text,model,model_policy:modelPolicy,attachments:uploaded,agent:$("route-mode").value==="agent",route:$("route-mode").value==="agent"?"auto":$("route-mode").value,review:$("review-mode").value,thinking:$("thinking-mode").value,thinking_depth:$("thinking-depth").value,grounding:$("grounding-mode").checked?"auto":"off"}),signal:aborter.signal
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
        shuntFrame(frame);
        if(frame.type==="delta"){result.textContent+=frame.text;scrollDown();}
        else if(frame.type==="route"){
          $("metrics").textContent=routeLabel(frame.route)||"Генерация ответа…";
        }
        else if(frame.type==="thinking"){
          $("metrics").textContent=({starting:"Запускаю мышление…",thinking:"Модель обдумывает…",answer:"Готовлю ответ…",fallback:"Мышление не завершилось — обычный ответ…"})[frame.phase]||"Генерация ответа…";
        }
        else if(frame.type==="review"){
          $("metrics").textContent=({draft:"Готовлю черновик…",review:"Проверяю ответ…",repair:"Исправляю ответ…",recheck:"Повторно проверяю…"})[frame.phase]||"Самопроверка…";
        }
        else if(frame.type==="tool"){
          const details={tool:frame.name,arguments:frame.arguments,result:frame.result};
          message("tool",JSON.stringify(details,null,2).slice(0,8000));
          scrollDown();
        }
        else if(frame.type==="error")throw new Error(frame.message);
        else if(frame.type==="done"){
          finished=true;
          $("metrics").classList.remove("generating");
          $("metrics").textContent=(frame.tokens_per_second!==null?frame.tokens_per_second+" токенов/с":hint)+(frame.recalled?" · из архива: "+frame.recalled:"")+(frame.documents?.length?" · документов: "+frame.documents.length:"")+(frame.summary_sources?.length?" · из конспекта: "+frame.summary_sources.length:"")+(frame.recall_links?.length?" · связей: "+frame.recall_links.length:"")+(frame.episode_sources?.length?" · эпизодов: "+frame.episode_sources.length:"")+(frame.memory_conflicts?.length?" · устаревших упоминаний: "+frame.memory_conflicts.length:"")+(frame.memory_correction_pending?" · поправка ожидает подтверждения":"")+(reviewLabel(frame.review)?" · "+reviewLabel(frame.review):"")+(routeLabel(frame.route)?" · "+routeLabel(frame.route):"")+(groundingLabel(frame.grounding)?" · "+groundingLabel(frame.grounding):"");
        }
      }
    }
    if(!finished)throw new Error("Поток оборвался");
  } catch(e){
    shuntState(e.name==="AbortError"?"cancelled":"error");
    notice(e.name==="AbortError"?"Генерация остановлена клиентом. Движок может завершать текущий запрос.":e.message);
    $("metrics").textContent=hint;
  } finally{
    aborter?.abort(); aborter=null; busy=false; $("metrics").classList.remove("generating"); controls();
    try { current=await api("/api/chats/"+current.id); renderMessages(current.messages); await syncChats(); }catch(e){notice(e.message);}
    controls(); $("prompt").focus();
  }
  return finished;
}
let searchTimer=null;
async function searchHistory(query){
  const q=query.trim();
  if(!q){$("search-results").hidden=true;$("chats").hidden=false;$("search-results").replaceChildren();return;}
  try{
    const response=await fetch("/api/search?q="+encodeURIComponent(q)+($("project-filter").value==="all"?"":"&project_id="+encodeURIComponent($("project-filter").value)),{headers:{"X-Eidrum-Token":token}});
    const data=await response.json();
    if(!response.ok)throw new Error(data.error||"Ошибка поиска");
    const box=$("search-results");box.replaceChildren();$("chats").hidden=true;box.hidden=false;
    if(!data.results.length){const empty=document.createElement("div");empty.className="search-empty";empty.textContent="Ничего не найдено";box.append(empty);return;}
    for(const result of data.results){
      const button=document.createElement("button");button.className="search-result";button.type="button";
      const title=document.createElement("strong");title.textContent=result.title;
      const snippet=document.createElement("span");snippet.textContent=result.snippet;
      button.append(title,snippet);button.onclick=()=>{$("history-search").value="";searchHistory("");loadChat(result.id);};box.append(button);
    }
  }catch(e){notice(e.message);}
}
$("history-search").oninput=()=>{clearTimeout(searchTimer);searchTimer=setTimeout(()=>searchHistory($("history-search").value),180);};

function memoryModeLabel(mode){
  return ({shared:"общая",personal:"личная",mixed:"смешанная",off:"выключена"})[mode]||"общая";
}
function memoryStatus(value=""){$("memory-status").textContent=value;}
function currentMemoryScope(){
  const profile=current||selectedNewCharacter();
  const mode=profile?.memory_mode||"shared";
  if(mode==="off")return "all";
  if(mode==="shared")return "shared";
  const id=current?current.persona_profile_id:profile?.id;
  return id!=null?String(id):"all";
}
async function renderMemory(preferredScope=null){
  const data=await api("/api/memory");
  const adopt=$("recall-adopt");
  adopt.hidden=!current?.legacy_recall_count||current?.memory_mode==="off";
  adopt.textContent="Подключить старую историю чата ("+(current?.legacy_recall_count||0)+")";
  const adoptAll=$("recall-adopt-all");
  adoptAll.hidden=!data.legacy_recall_count;
  adoptAll.textContent="Подключить старую историю всех чатов ("+(data.legacy_recall_count||0)+")";
  const select=$("memory-scope"),previous=preferredScope??select.value;
  select.replaceChildren(new Option("Общая","shared"));
  const names=new Map();
  for(const scope of data.scopes||[]){
    const title=scope.name+(scope.archived?" (архив)":"");
    names.set(scope.id,title);
    select.add(new Option("Личная · "+title,String(scope.id)));
  }
  select.add(new Option("Все области (обзор)","all"));
  select.value=[...select.options].some(o=>o.value===previous)?previous:"shared";
  const scope=select.value;
  const project=$("memory-project").value;
  $("memory-add").disabled=scope==="all"||project==="all";
  $("memory-curate").disabled=!current||current.memory_mode==="off"||busy;
  $("memory-curate").textContent="\u0420\u0430\u0437\u043e\u0431\u0440\u0430\u0442\u044c "+(current?"\u0442\u0435\u043a\u0443\u0449\u0438\u0439 \u0447\u0430\u0442":"\u0447\u0430\u0442")+" \u043d\u0430 \u043f\u0430\u043c\u044f\u0442\u044c";
  const matches=item=>(project==="all"||projectValue(item.project_id)===project)&&(scope==="all"||(scope==="shared"?item.persona_id==null:String(item.persona_id)===scope));
  const scopeName=item=>item.persona_id==null?"Общая":(names.get(item.persona_id)||item.persona_name||("Персонаж #"+item.persona_id));
  const state=$("memory-state").value;
  const pending=(data.suggestions||[]).filter(matches),memories=(data.memories||[]).filter(matches)
    .filter(item=>state==="all"||(state==="retired"?item.retired_at!=null:item.retired_at==null));
  memoryStatus("Режим текущего чата: "+memoryModeLabel(current?.memory_mode||selectedNewCharacter()?.memory_mode||"shared")
    +(scope==="all"?". Выбери область, чтобы добавить факт.":". Новые факты сохраняются в выбранной области."));
  const graph=data.knowledge||{};
  const graphState=graph.error?"\u043e\u0448\u0438\u0431\u043a\u0430 \u043c\u043e\u0434\u0435\u043b\u0438":(graph.pending?"\u043e\u0431\u0440\u0430\u0431\u043e\u0442\u043a\u0430":"\u0430\u043a\u0442\u0443\u0430\u043b\u0435\u043d");
  memoryStatus($("memory-status").textContent+" \u0413\u0440\u0430\u0444 \u0437\u043d\u0430\u043d\u0438\u0439: "+(graph.relations||0)+" \u0441\u0432\u044f\u0437\u0435\u0439, "+(graph.pending||0)+" \u0432 \u043e\u0447\u0435\u0440\u0435\u0434\u0438 ("+graphState+").");
  const curator=data.curator||{};
  const curatorState=curator.error?"\u043e\u0448\u0438\u0431\u043a\u0430":((curator.pending_chats||0)?"\u043e\u0431\u0440\u0430\u0431\u043e\u0442\u043a\u0430":"\u043e\u0436\u0438\u0434\u0430\u043d\u0438\u0435 \u043d\u043e\u0432\u044b\u0445 \u0441\u043e\u043e\u0431\u0449\u0435\u043d\u0438\u0439");
  memoryStatus($("memory-status").textContent+" \u041a\u0443\u0440\u0430\u0442\u043e\u0440 \u043f\u0430\u043c\u044f\u0442\u0438: "+(curator.pending_chats||0)+" \u0434\u0438\u0430\u043b\u043e\u0433\u043e\u0432 \u0432 \u043e\u0447\u0435\u0440\u0435\u0434\u0438 ("+curatorState+").");
  const suggestions=$("memory-suggestions");suggestions.replaceChildren();
  if(!pending.length){
    const empty=document.createElement("p");empty.className="memory-empty";empty.textContent="Новых предложений нет.";suggestions.append(empty);
  }else{
    for(const item of pending){
      const row=document.createElement("div");row.className="memory-item memory-suggestion";
      const category=document.createElement("span");category.className="memory-category";category.textContent=scopeName(item)+" · "+projectName(item.project_id)+" · "+item.category+(item.fact_key?" · "+item.fact_key:"");
      const content=document.createElement("p");content.textContent=item.content;
      const evidence=document.createElement("p");evidence.className="memory-help";
      if(item.evidence_quote)evidence.textContent="\u0418\u0441\u0442\u043e\u0447\u043d\u0438\u043a #"+item.source_message_id+": \""+item.evidence_quote+"\" ? "+Math.round((item.confidence||0)*100)+"%";
      const previous=document.createElement("p");previous.className="memory-help";
      if(item.stale)previous.textContent="Предложение устарело: факт уже изменился.";
      else if(item.previous_content)previous.textContent="Было: "+item.previous_content;
      previous.hidden=!previous.textContent;
      const actions=document.createElement("div");actions.className="memory-actions";
      const approve=document.createElement("button");approve.type="button";approve.className="memory-approve";approve.textContent=item.previous_content?"Обновить факт":"Сохранить";approve.disabled=!!item.stale;
      approve.onclick=async()=>{try{await api("/api/memory/suggestions/"+item.id,"POST",{});await renderMemory();memoryStatus("Сохранено: "+scopeName(item)+".");}catch(e){memoryStatus(e.message);}};
      const reject=document.createElement("button");reject.type="button";reject.className="memory-remove";reject.textContent="Не сохранять";
      reject.onclick=async()=>{try{await api("/api/memory/suggestions/"+item.id,"DELETE",{});await renderMemory();}catch(e){memoryStatus(e.message);}};
      actions.append(approve,reject);row.append(category,previous,content);if(evidence.textContent)row.append(evidence);row.append(actions);suggestions.append(row);
    }
  }
  const list=$("memory-list");list.replaceChildren();
  if(!memories.length){const empty=document.createElement("p");empty.className="memory-empty";empty.textContent="Сохранённая память пока пуста.";list.append(empty);return;}
  const date=value=>new Date(value*1000).toLocaleString("ru-RU");
  for(const item of memories){
    const row=document.createElement("div");row.className="memory-item";
    const category=document.createElement("span");category.className="memory-category";
    category.textContent=scopeName(item)+" · "+projectName(item.project_id)+" · "+item.category+(item.fact_key?" · "+item.fact_key:"");
    const content=document.createElement("p");content.textContent=item.content;
    const period=document.createElement("p");period.className="memory-help";
    period.textContent=(item.retired_at!=null?"Архив · ":"Актуально · ")+"с "+date(item.valid_from)+(item.retired_at!=null?" до "+date(item.retired_at):"");
    const actions=document.createElement("div");actions.className="memory-actions";
    const edit=document.createElement("button");edit.type="button";edit.textContent="Изменить";edit.disabled=item.retired_at!=null;
    edit.onclick=async()=>{
      const next=prompt("Изменить факт (предыдущая версия сохранится):",item.content);if(next===null||!next.trim())return;
      const nextCategory=prompt("Категория:",item.category);if(nextCategory===null)return;
      const key=prompt("Ключ обновляемого факта (можно оставить пустым):",item.fact_key||"");if(key===null)return;
      try{await api("/api/memory/"+item.id,"PATCH",{content:next.trim(),category:nextCategory.trim()||"Общее",fact_key:key.trim()});await renderMemory();}
      catch(e){memoryStatus(e.message);}
    };
    const history=document.createElement("button");history.type="button";history.textContent="История ("+(item.revision_count||0)+")";
    const versions=document.createElement("div");versions.className="memory-list";versions.hidden=true;
    history.onclick=async()=>{
      if(!versions.hidden){versions.hidden=true;return;}
      try{
        const data=await api("/api/memory/"+item.id+"/history");versions.replaceChildren();
        const all=data.versions||[];
        if(!all.length){const p=document.createElement("p");p.className="memory-help";p.textContent="Предыдущих версий нет.";versions.append(p);}
        for(const v of all){
          const entry=document.createElement("div");entry.className="memory-item";
          const caption=document.createElement("span");caption.className="memory-category";caption.textContent=date(v.valid_from)+" — "+date(v.valid_until)+(v.fact_key?" · "+v.fact_key:"");
          const text=document.createElement("p");text.textContent=v.content;entry.append(caption,text);versions.append(entry);
        }
        versions.hidden=false;
      }catch(e){memoryStatus(e.message);}
    };
    const retire=document.createElement("button");retire.type="button";retire.textContent=item.retired_at!=null?"Восстановить":"В архив";
    retire.onclick=async()=>{
      const action=item.retired_at!=null?"restore":"retire";
      if(!confirm(action==="restore"?"Вернуть факт в актуальную память?":"Факт больше не будет считаться актуальным. История сохранится."))return;
      try{await api("/api/memory/"+item.id+"/"+action,"POST",{confirm:true});await renderMemory();}catch(e){memoryStatus(e.message);}
    };
    const remove=document.createElement("button");remove.type="button";remove.className="memory-remove";remove.textContent="Удалить";
    remove.onclick=async()=>{if(!confirm("Удалить факт и все его версии? Исходная переписка при этом останется."))return;try{await api("/api/memory/"+item.id,"DELETE",{});await renderMemory();}catch(e){memoryStatus(e.message);}};
    actions.append(edit,history,retire,remove);row.append(category,content,period);
    if(item.evidence_quote){const evidence=document.createElement("p");evidence.className="memory-help";evidence.textContent="\u0418\u0441\u0442\u043e\u0447\u043d\u0438\u043a #"+item.source_message_id+": \""+item.evidence_quote+"\"";row.append(evidence);}
    row.append(actions,projectMoveControl(item,"/api/memory/"+item.id+"/project",memoryStatus,renderMemory,"Project facts can be moved between projects."),versions);list.append(row);
  }
}


$("memory-open").onclick=async()=>{
  if(busy)return;
  projectOptions($("memory-project"),{all:true});
  $("memory-project").value=projectValue(activeProject());
  $("memory-dialog").showModal();
  try{await renderMemory();await refreshSemanticMemory();}catch(e){memoryStatus(e.message);}
};
$("memory-close").onclick=()=>$("memory-dialog").close();
$("memory-project").onchange=()=>renderMemory().catch(e=>memoryStatus(e.message));
$("memory-scope").onchange=()=>renderMemory().catch(e=>memoryStatus(e.message));
$("memory-state").onchange=()=>renderMemory().catch(e=>memoryStatus(e.message));
$("memory-curate").onclick=async()=>{
  if(!current||busy)return;
  const button=$("memory-curate");button.disabled=true;
  memoryStatus("\u0410\u043d\u0430\u043b\u0438\u0437\u0443\u044e \u0434\u0438\u0430\u043b\u043e\u0433 \u043b\u043e\u043a\u0430\u043b\u044c\u043d\u043e\u0439 \u043c\u043e\u0434\u0435\u043b\u044c\u044e. \u041f\u0430\u043c\u044f\u0442\u044c \u043f\u043e\u043a\u0430 \u043d\u0435 \u0438\u0437\u043c\u0435\u043d\u044f\u0435\u0442\u0441\u044f...");
  try{
    const result=await api("/api/memory/curate","POST",{chat_id:current.id});
    await renderMemory();
    memoryStatus(`\u041c\u043e\u0434\u0435\u043b\u044c ${result.model}: \u043d\u0430\u0439\u0434\u0435\u043d\u043e ${result.candidates}, \u043d\u043e\u0432\u044b\u0445 \u043f\u0440\u0435\u0434\u043b\u043e\u0436\u0435\u043d\u0438\u0439 ${result.added}, \u0434\u0443\u0431\u043b\u0435\u0439 ${result.duplicates}. \u041d\u0438\u0447\u0435\u0433\u043e \u043d\u0435 \u0441\u043e\u0445\u0440\u0430\u043d\u0435\u043d\u043e \u0431\u0435\u0437 \u0442\u0432\u043e\u0435\u0433\u043e \u043e\u0434\u043e\u0431\u0440\u0435\u043d\u0438\u044f.`);
  }catch(e){memoryStatus(e.message);}
  finally{button.disabled=!current||current.memory_mode==="off";}
};
async function refreshSemanticMemory(){
  const select=$("semantic-model"),status=$("semantic-status");
  try{
    const data=await api("/api/memory/semantic?models=1");
    const before=data.model||select.value;select.replaceChildren(new Option("\u041e\u0442\u043a\u043b\u044e\u0447\u0435\u043d\u043e", ""));
    for(const model of data.models||[])select.add(new Option(model,model));
    select.value=[...select.options].some(o=>o.value===before)?before:"";
    $("semantic-install").hidden=(data.models||[]).length>0;
    status.textContent=`\u0418\u043d\u0434\u0435\u043a\u0441: ${data.indexed}/${data.total}; \u0444\u0440\u0430\u0433\u043c\u0435\u043d\u0442\u043e\u0432: ${data.chunks}; ${data.error||""}`;
  }catch(e){status.textContent=e.message;}
}
$("semantic-refresh").onclick=refreshSemanticMemory;
$("semantic-save").onclick=async()=>{
  const button=$("semantic-save");button.disabled=true;
  try{const data=await api("/api/memory/semantic","POST",{model:$("semantic-model").value});
    $("semantic-status").textContent=`\u041c\u043e\u0434\u0435\u043b\u044c: ${data.model||"\u0432\u044b\u043a\u043b\u044e\u0447\u0435\u043d"}; \u0438\u043d\u0434\u0435\u043a\u0441 ${data.indexed}/${data.total}.`;
  }catch(e){$("semantic-status").textContent=e.message;}
  finally{button.disabled=false;}
};



const agentTaskStatuses={planned:"План",active:"В работе",paused:"На паузе",completed:"Завершена",failed:"Ошибка"};
const agentRoleLabels={coordinator:"Координатор",researcher:"Исследователь",developer:"Разработчик",auditor:"Аудитор",archivist:"Архивариус"};
const agentStepStatuses={pending:"Ожидает",in_progress:"В работе",completed:"Готово",blocked:"Блокер"};
async function refreshAgentProfiles(){
  const list=$("agent-profiles-list");list.replaceChildren();
  try{
    const data=await api("/api/agent/profiles");
    for(const profile of data.profiles){
      const card=document.createElement("section");card.className="agent-profile-card";card.dataset.role=profile.role;
      const title=document.createElement("strong");title.textContent=profile.name+" · "+profile.purpose;card.append(title);
      const modelLabel=document.createElement("label");modelLabel.textContent="Локальная модель";
      const model=document.createElement("select");model.className="agent-profile-model";
      model.add(new Option("Модель исполнителя по умолчанию",""));
      for(const option of $("models").options){if(option.value)model.add(new Option(option.textContent,option.value));}
      if(profile.model&&![...model.options].some(option=>option.value===profile.model))
        model.add(new Option(profile.model+" (не установлена)",profile.model));
      model.value=profile.model||"";
      modelLabel.append(model);card.append(modelLabel);
      const instructionLabel=document.createElement("label");instructionLabel.textContent="Инструкция специалиста";
      const instructions=document.createElement("textarea");instructions.className="agent-profile-instructions";
      instructions.rows=3;instructions.maxLength=5000;instructions.value=profile.instructions;
      instructionLabel.append(instructions);card.append(instructionLabel);
      list.append(card);
    }
  }catch(e){const error=document.createElement("span");error.className="search-empty";error.textContent=e.message;list.append(error);}
}
async function saveAgentProfiles(){
  const profiles=[...$("agent-profiles-list").querySelectorAll(".agent-profile-card")].map(card=>({
    role:card.dataset.role,
    model:card.querySelector(".agent-profile-model").value,
    instructions:card.querySelector(".agent-profile-instructions").value
  }));
  const button=$("agent-profiles-save");button.disabled=true;
  try{
    await api("/api/agent/profiles","PUT",{profiles});
    $("agent-tasks-status").textContent="Профили специалистов сохранены.";
    await refreshAgentProfiles();
  }catch(e){$("agent-tasks-status").textContent=e.message;}
  finally{button.disabled=false;}
}
$("agent-profiles-refresh").onclick=refreshAgentProfiles;
$("agent-profiles-save").onclick=saveAgentProfiles;

const agentEventLabels={
  run_started:"Запуск",step_started:"Начало этапа",tool_started:"Вызов инструмента",
  tool_result:"Результат инструмента",step_result:"Ответ специалиста",review:"Проверка",
  step_completed:"Этап подтверждён",run_completed:"Задача завершена",run_paused:"Пауза",
  run_error:"Ошибка исполнения",run_recovered:"Восстановление после прерывания"
};
function createAgentJournal(taskId){
  const details=document.createElement("details");details.className="agent-journal";
  const summary=document.createElement("summary");summary.textContent="Журнал исполнения";
  const toolbar=document.createElement("div");toolbar.className="tools-toolbar";
  const reload=document.createElement("button");reload.type="button";reload.className="secondary";reload.textContent="Обновить";
  const older=document.createElement("button");older.type="button";older.className="secondary";older.textContent="Ранее";older.hidden=true;
  const list=document.createElement("div");list.className="agent-journal-list";
  const status=document.createElement("p");status.className="agent-task-note";
  toolbar.append(reload,older);details.append(summary,toolbar,list,status);
  let cursor=null,loaded=false,busy=false;
  async function load(append=false){
    if(busy)return;
    busy=true;reload.disabled=true;older.disabled=true;status.textContent="Загружаю…";
    try{
      const data=await api("/api/agent/tasks/"+taskId+"/events?limit=50"+(append&&cursor?"&before="+cursor:""));
      if(!append)list.replaceChildren();
      for(const event of data.events){
        const row=document.createElement("details");row.className="agent-journal-event";
        const heading=document.createElement("summary");
        const meta=document.createElement("span");meta.className="agent-step-meta";
        meta.textContent=new Date(event.created*1000).toLocaleString()
          +(event.step_index!=null?" · Этап "+(event.step_index+1):"")
          +(event.role?" · "+(agentRoleLabels[event.role]||event.role):"")
          +(event.model?" · "+event.model:"");
        const title=document.createElement("strong");
        title.textContent=(agentEventLabels[event.kind]||event.kind)
          +(event.data?.name?" · "+event.data.name:"")
          +(event.data?.verdict?" · "+event.data.verdict.toUpperCase():"");
        heading.append(title,meta);
        const body=document.createElement("pre");body.textContent=JSON.stringify(event.data,null,2);
        row.append(heading,body);list.append(row);
      }
      cursor=data.next_before;older.hidden=!cursor;loaded=true;
      status.textContent=list.childElementCount?"Последние события — сверху.":"Автоматических запусков ещё не было.";
    }catch(error){status.textContent=error.message;}
    finally{busy=false;reload.disabled=false;older.disabled=false;}
  }
  details.ontoggle=()=>{if(details.open&&!loaded)load();};
  reload.onclick=()=>load();
  older.onclick=()=>load(true);
  return details;
}

async function refreshAgentTasks(){
  const critic=$("agent-critic-model");
  const selected=critic.value;
  critic.replaceChildren(new Option("Та же модель, что исполнитель",""));
  for(const option of $("models").options){if(option.value)critic.add(new Option(option.textContent,option.value));}
  critic.value=[...critic.options].some(option=>option.value===selected)?selected:"";
  const list=$("agent-tasks-list");list.replaceChildren();
  try{
    const data=await api("/api/agent/tasks"+projectQuery(activeProject()));
    $("agent-tasks-heading").textContent="Задачи · "+projectName(activeProject());
    const runner=await api("/api/agent/runner");
    $("agent-tasks-status").textContent=runner.running
      ? "Задача #"+runner.task_id+" · "+(runner.current_agent||"Исполнитель")+" · "+(runner.current_agent_model||runner.model)+(runner.pause_requested?" · пауза запрошена":"")
      : "Исполнитель свободен.";
    if(!data.tasks.length){const empty=document.createElement("span");empty.className="search-empty";empty.textContent="Сохранённых задач пока нет.";list.append(empty);return;}
    for(const task of data.tasks){
      const executing=runner.running&&runner.task_id===task.id;
      const card=document.createElement("article");card.className="agent-task-card";
      const head=document.createElement("div");head.className="agent-task-head";
      const title=document.createElement("strong");title.textContent="#"+task.id+" · "+task.title;
      const status=document.createElement("select");status.className="agent-task-status";
      for(const [value,label] of Object.entries(agentTaskStatuses)){const option=document.createElement("option");option.value=value;option.textContent=label;status.append(option);}
      status.value=task.status;
      status.disabled=executing;
      status.onchange=async()=>{try{await api("/api/agent/tasks/"+task.id,"PATCH",{status:status.value});await refreshAgentTasks();}catch(e){$("agent-tasks-status").textContent=e.message;}};
      head.append(title,status);card.append(head);
      if(!executing)card.append(projectMoveControl(task,"/api/agent/tasks/"+task.id+"/project",v=>$("agent-tasks-status").textContent=v,refreshAgentTasks,"Рабочие файлы автоматически не переносятся."));
      const objective=document.createElement("p");objective.className="agent-task-objective";objective.textContent=task.objective;card.append(objective);
      const steps=document.createElement("div");steps.className="agent-task-steps";
      task.steps.forEach((step,index)=>{
        const row=document.createElement("div");row.className="agent-task-step";
        const label=document.createElement("span");label.textContent=(index+1)+". "+step.title;
        const button=document.createElement("button");button.type="button";button.className="agent-step-state state-"+step.status;
        button.textContent=agentStepStatuses[step.status]||step.status;
        button.disabled=executing;
        button.onclick=async()=>{
          const next=step.status==="completed"?"pending":"completed";
          try{await api("/api/agent/tasks/"+task.id,"PATCH",{status:"active",step_index:index,step_status:next});await refreshAgentTasks();}
          catch(e){$("agent-tasks-status").textContent=e.message;}
        };
        row.append(label,button);steps.append(row);
        if(step.status==="completed"){
          const completedBy=document.createElement("p");completedBy.className="agent-step-meta";
          completedBy.textContent=step.agent_role
            ? "Выполнил: "+(agentRoleLabels[step.agent_role]||step.agent_role)+(step.agent_model?" · "+step.agent_model:"")
            : "Отмечено вручную";
          steps.append(completedBy);
        }else{
          const roleLabel=document.createElement("label");roleLabel.className="agent-step-role";
          roleLabel.append("Специалист");
          const role=document.createElement("select");
          role.setAttribute("aria-label","Специалист этапа "+(index+1));
          const automatic=agentRoleLabels[step.suggested_role]||"Координатор";
          role.add(new Option("Авто · "+automatic,""));
          for(const [key,name] of Object.entries(agentRoleLabels))role.add(new Option(name,key));
          role.value=step.assigned_role||"";
          const previousRole=role.value;
          role.disabled=executing;
          role.onchange=async()=>{
            role.disabled=true;
            try{
              await api("/api/agent/tasks/"+task.id,"PATCH",{step_index:index,assigned_role:role.value});
              await refreshAgentTasks();
            }catch(e){role.value=previousRole;role.disabled=false;$("agent-tasks-status").textContent=e.message;}
          };
          roleLabel.append(role);steps.append(roleLabel);
        }
        if(step.note){const note=document.createElement("p");note.className="agent-task-note";note.textContent=step.note;steps.append(note);}
      });
      card.append(steps);
      if(task.notes){const note=document.createElement("p");note.className="agent-task-note";note.textContent=task.notes;card.append(note);}
      card.append(createAgentJournal(task.id));
      const foot=document.createElement("div");foot.className="agent-task-foot";
      const updated=document.createElement("span");updated.textContent="Обновлено: "+new Date(task.updated*1000).toLocaleString();
      const actions=document.createElement("div");actions.className="agent-task-actions";
      if(task.status!=="completed"&&task.status!=="failed"){
        const run=document.createElement("button");run.type="button";run.className="secondary agent-run-button";
        const active=executing;
        run.textContent=active?(runner.pause_requested?"Остановка…":"Пауза"):task.status==="paused"?"Продолжить":"Запустить";
        run.disabled=active?runner.pause_requested:runner.running;
        run.onclick=async()=>{
          run.disabled=true;
          try{
            if(active) await api("/api/agent/tasks/"+task.id+"/pause","POST",{});
            else await api("/api/agent/tasks/"+task.id+"/run","POST",{model:$("models").value,critic_model:$("agent-critic-model").value});
            await refreshAgentTasks();
          }catch(e){$("agent-tasks-status").textContent=e.message;}
          finally{run.disabled=false;}
        };
        actions.append(run);
      }
      const remove=document.createElement("button");remove.type="button";remove.className="text-danger";remove.textContent="Удалить";
      remove.disabled=executing;
      remove.onclick=async()=>{if(!confirm("Удалить сохранённый план #"+task.id+"?"))return;try{await api("/api/agent/tasks/"+task.id,"DELETE",{});await refreshAgentTasks();}catch(e){$("agent-tasks-status").textContent=e.message;}};
      actions.append(remove);foot.append(updated,actions);card.append(foot);list.append(card);
    }
  }catch(e){const error=document.createElement("span");error.className="search-empty";error.textContent=e.message;list.append(error);}
}
$("agent-tasks-open").onclick=async()=>{$("agent-tasks-dialog").showModal();$("agent-tasks-status").textContent="";await Promise.all([refreshAgentTasks(),refreshAgentProfiles()]);};
$("agent-tasks-close").onclick=()=>$("agent-tasks-dialog").close();
$("agent-tasks-refresh").onclick=refreshAgentTasks;
$("agent-task-decompose").onclick=async()=>{
  const objective=$("agent-task-objective").value.trim();
  if(!objective){$("agent-tasks-status").textContent="Сначала опиши цель задачи.";return;}
  const button=$("agent-task-decompose");button.disabled=true;
  $("agent-tasks-status").textContent="Модель разбивает цель на этапы…";
  try{
    const result=await api("/api/agent/decompose","POST",{objective,model:$("models").value});
    $("agent-task-steps").value=result.steps.join("\n");
    $("agent-tasks-status").textContent="План подготовлен. Проверь этапы и сохрани.";
  }catch(e){$("agent-tasks-status").textContent=e.message;}
  finally{button.disabled=false;}
};
$("agent-task-create").onclick=async()=>{
  const title=$("agent-task-title").value.trim(),objective=$("agent-task-objective").value.trim();
  const steps=$("agent-task-steps").value.split("\n").map(value=>value.trim()).filter(Boolean);
  if(!title||!objective||!steps.length){$("agent-tasks-status").textContent="Заполни название, цель и хотя бы один этап.";return;}
  const button=$("agent-task-create");button.disabled=true;
  try{
    await api("/api/agent/tasks","POST",{title,objective,steps,project_id:activeProject()});
    $("agent-task-title").value="";$("agent-task-objective").value="";$("agent-task-steps").value="";
    $("agent-tasks-status").textContent="План сохранён локально.";
    await refreshAgentTasks();
  }catch(e){$("agent-tasks-status").textContent=e.message;}
  finally{button.disabled=false;}
};

function formatBytes(value){
  if(value<1024)return value+" B";
  const units=["КБ","МБ","ГБ","ТБ"];let n=value/1024,index=0;
  while(n>=1024&&index<units.length-1){n/=1024;index++;}
  return n.toFixed(1)+" "+units[index];
}
async function refreshLocalTools(){
  $("tools-status").textContent="Получаю системные показатели…";
  try{
    const data=await api("/api/tools/status");
    const uptime=Math.floor(data.uptime_seconds/3600),days=Math.floor(uptime/24),hours=uptime%24;
    $("tools-status").replaceChildren();
    const values=[
      ["CPU",data.cpu_percent.toFixed(1)+"%"],
      ["ОЗУ",formatBytes(data.memory.used)+" / "+formatBytes(data.memory.total)+" · "+data.memory.percent+"%"],
      ["Диск",formatBytes(data.disk.free)+" свободно из "+formatBytes(data.disk.total)],
      ["Аптайм",days+" дн. "+hours+" ч."],
      ["Сеть", "↑ "+(data.network.sent_bytes_per_second*8/1000000).toFixed(2)+" Мбит/с · ↓ "+(data.network.received_bytes_per_second*8/1000000).toFixed(2)+" Мбит/с"]
    ];
    for(const [label,value] of values){const row=document.createElement("div");row.className="tools-stat";const a=document.createElement("span");a.textContent=label;const b=document.createElement("strong");b.textContent=value;row.append(a,b);$("tools-status").append(row);}
    const processes=await api("/api/tools/processes");
    const list=$("tools-processes");list.replaceChildren();
    for(const item of processes.processes){const row=document.createElement("div");row.className="tools-process";const name=document.createElement("span");name.textContent=item.name+" · "+item.pid;const memory=document.createElement("span");memory.textContent=formatBytes(item.memory);row.append(name,memory);list.append(row);}
    await refreshWorkspaceFiles();
  }catch(e){$("tools-status").textContent=e.message;}
}
$("tools-open").onclick=async()=>{$("tools-dialog").showModal();await refreshLocalTools();};
$("tools-close").onclick=()=>$("tools-dialog").close();
async function refreshWorkspaceFiles(){
  const box=$("workspace-files");box.replaceChildren();
  try{
    const project=activeProject();
    $("workspace-heading").textContent="Материалы · "+projectName(project);
    const data=await api("/api/workspace"+projectQuery(project));
    if(!data.files.length){const empty=document.createElement("span");empty.className="search-empty";empty.textContent="Пока нет сохранённых материалов.";box.append(empty);return;}
    for(const file of data.files){
      const row=document.createElement("div");row.className="tools-process";
      const name=document.createElement("span");name.textContent=file.name+" · "+formatBytes(file.size);
      const download=document.createElement("button");download.type="button";download.className="secondary";download.textContent="Скачать";
      download.onclick=async()=>{
        try{
          const item=await api("/api/workspace/"+encodeURIComponent(file.name)+projectQuery(project));
          const blob=new Blob([item.content],{type:"text/plain;charset=utf-8"}),url=URL.createObjectURL(blob),link=document.createElement("a");
          link.href=url;link.download=item.name;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
        }catch(e){$("tools-message").textContent=e.message;}
      };
      row.append(name,download);box.append(row);
    }
  }catch(e){const error=document.createElement("span");error.className="search-empty";error.textContent=e.message;box.append(error);}
}
$("tools-refresh").onclick=refreshLocalTools;
$('workspace-refresh').onclick=refreshWorkspaceFiles;
$("tools-launch").onclick=async()=>{
  const app=$("tools-app").value,label=$("tools-app").selectedOptions[0].textContent;
  if(!confirm("Разрешаешь EIDRUM запустить приложение Windows: "+label+"?"))return;
  try{await api("/api/tools/launch","POST",{app});$("tools-message").textContent=label+" запущен."; }catch(e){$("tools-message").textContent=e.message;}
};
$("tools-open-url").onclick=async()=>{
  const url=$("tools-url").value.trim();
  if(!url){$("tools-message").textContent="Введи ссылку.";return;}
  if(!confirm("Открыть эту ссылку в браузере Windows?\\n"+url))return;
  try{await api("/api/tools/open-url","POST",{url});$("tools-message").textContent="Ссылка передана браузеру Windows.";}catch(e){$("tools-message").textContent=e.message;}
};
$("backup-open").onclick=async()=>{$("backup-dialog").showModal();await refreshBackupList();};
async function refreshBackupList(){
  const box=$("backup-list");box.replaceChildren();
  try{
    const data=await api("/api/backup/list");
    if(!data.files.length){const empty=document.createElement("span");empty.className="search-empty";empty.textContent="Резервных копий пока нет.";box.append(empty);return;}
    for(const file of data.files){
      const row=document.createElement("div");row.className="tools-process";
      const info=document.createElement("span");info.textContent=file.name+" · "+formatBytes(file.size);
      const download=document.createElement("button");download.type="button";download.className="secondary";download.textContent="Скачать";
      download.onclick=async()=>{
        try{
          const response=await fetch("/api/backup/download/"+encodeURIComponent(file.name),{headers:{"X-Eidrum-Token":token}});
          if(!response.ok){const error=await response.json();throw new Error(error.error||"Ошибка скачивания");}
          const blob=await response.blob(),url=URL.createObjectURL(blob),link=document.createElement("a");
          link.href=url;link.download=file.name;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
        }catch(e){$("backup-status").textContent=e.message;}
      };
      row.append(info,download);box.append(row);
    }
  }catch(e){const error=document.createElement("span");error.className="search-empty";error.textContent=e.message;box.append(error);}
}
$("backup-close").onclick=()=>$("backup-dialog").close();
$('backup-list-refresh').onclick=refreshBackupList;
$("backup-export").onclick=async()=>{
  const button=$("backup-export");button.disabled=true;$("backup-status").textContent="Создаю архив локальных данных…";
  try{
    const response=await fetch("/api/backup/export",{headers:{"X-Eidrum-Token":token}});
    if(!response.ok){const err=await response.json();throw new Error(err.error||"Ошибка экспорта");}
    const blob=await response.blob(),url=URL.createObjectURL(blob),link=document.createElement("a");
    link.href=url;link.download="EIDRUM-backup-"+new Date().toISOString().slice(0,10)+".zip";link.click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
    $("backup-status").textContent="Архив создан · "+(blob.size/1024/1024).toFixed(1)+" МБ.";
  }catch(e){$("backup-status").textContent=e.message;}
  finally{button.disabled=false;}
};
$("backup-import").onclick=async()=>{
  const file=$("backup-file").files?.[0];
  if(!file){$("backup-status").textContent="Выбери ZIP-архив.";return;}
  if(file.size>128*1024*1024){$("backup-status").textContent="Архив больше 128 МБ.";return;}
  if(!confirm("Восстановление заменит текущую историю, память, персонажей, вложения и изображения. Перед этим EIDRUM создаст автоматическую копию текущих данных. Продолжить?"))return;
  const button=$("backup-import");button.disabled=true;$("backup-status").textContent="Проверяю архив и восстанавливаю данные…";
  try{
    const encoded=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(",")[1]);reader.onerror=()=>reject(new Error("Не удалось прочитать ZIP"));reader.readAsDataURL(file);});
    const result=await api("/api/backup/import","POST",{data:encoded});
    $("backup-status").textContent="Восстановлено: "+result.chats+" чатов, "+result.memories+" фактов памяти, "+result.personas+" персонажей. Обновляю интерфейс…";
    setTimeout(()=>window.location.reload(),700);
  }catch(e){$("backup-status").textContent=e.message;}
  finally{button.disabled=false;}
};
let chatgptImportData="";
let chatgptImportPreview=null;
$("chatgpt-file").onchange=()=>{
  chatgptImportData="";chatgptImportPreview=null;$("chatgpt-import").disabled=true;
  $("chatgpt-status").textContent="";
};
async function readImportFile(file){
  return await new Promise((resolve,reject)=>{
    const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(",")[1]);
    reader.onerror=()=>reject(new Error("\u041d\u0435 \u0443\u0434\u0430\u043b\u043e\u0441\u044c \u043f\u0440\u043e\u0447\u0438\u0442\u0430\u0442\u044c \u0444\u0430\u0439\u043b"));reader.readAsDataURL(file);
  });
}
$("chatgpt-preview").onclick=async()=>{
  const files=Array.from($("chatgpt-file").files||[]);
  if(!files.length){$("chatgpt-status").textContent="\u0412\u044b\u0431\u0435\u0440\u0438 ZIP-\u0430\u0440\u0445\u0438\u0432 ChatGPT, conversations.json \u0438\u043b\u0438 \u043d\u0435\u0441\u043a\u043e\u043b\u044c\u043a\u043e \u043f\u0440\u043e\u043d\u0443\u043c\u0435\u0440\u043e\u0432\u0430\u043d\u043d\u044b\u0445 JSON-\u0444\u0430\u0439\u043b\u043e\u0432.";return;}
  const totalSize=files.reduce((sum,file)=>sum+file.size,0);
  if(totalSize>128*1024*1024){$("chatgpt-status").textContent="\u0421\u0443\u043c\u043c\u0430\u0440\u043d\u044b\u0439 \u0440\u0430\u0437\u043c\u0435\u0440 \u0444\u0430\u0439\u043b\u043e\u0432 \u043d\u0435 \u0434\u043e\u043b\u0436\u0435\u043d \u043f\u0440\u0435\u0432\u044b\u0448\u0430\u0442\u044c 128 \u041c\u0411.";return;}
  const button=$("chatgpt-preview");button.disabled=true;$("chatgpt-import").disabled=true;
  $("chatgpt-status").textContent="\u041f\u0440\u043e\u0432\u0435\u0440\u044f\u044e \u044d\u043a\u0441\u043f\u043e\u0440\u0442. \u0411\u0430\u0437\u0430 \u043f\u043e\u043a\u0430 \u043d\u0435 \u0438\u0437\u043c\u0435\u043d\u044f\u0435\u0442\u0441\u044f...";
  try{
    const encodedFiles=await Promise.all(files.map(readImportFile));
    const encoded=encodedFiles.length===1?encodedFiles[0]:encodedFiles;
    const result=await api("/api/import/chatgpt/preview","POST",{data:encoded});
    chatgptImportData=encoded;chatgptImportPreview=result;
    $("chatgpt-status").textContent=`\u041d\u0430\u0439\u0434\u0435\u043d\u043e: ${result.conversations} \u0447\u0430\u0442\u043e\u0432, ${result.messages} \u0441\u043e\u043e\u0431\u0449\u0435\u043d\u0438\u0439. \u0423\u0436\u0435 \u0438\u043c\u043f\u043e\u0440\u0442\u0438\u0440\u043e\u0432\u0430\u043d\u043e: ${result.already_imported||0}. \u041f\u0440\u043e\u043f\u0443\u0449\u0435\u043d\u043e \u043d\u0435\u043f\u043e\u0434\u0434\u0435\u0440\u0436\u0438\u0432\u0430\u0435\u043c\u044b\u0445: ${result.invalid_conversations||0}. \u0412\u043b\u043e\u0436\u0435\u043d\u0438\u044f \u0437\u0430\u043c\u0435\u043d\u044f\u044e\u0442\u0441\u044f \u043f\u043e\u043c\u0435\u0442\u043a\u0430\u043c\u0438, \u0431\u0435\u0437 \u043a\u043e\u043f\u0438\u0440\u043e\u0432\u0430\u043d\u0438\u044f \u0444\u0430\u0439\u043b\u043e\u0432. \u0411\u0443\u0434\u0435\u0442 \u0438\u043c\u043f\u043e\u0440\u0442\u0438\u0440\u043e\u0432\u0430\u043d\u0430 \u0442\u043e\u043b\u044c\u043a\u043e \u0430\u043a\u0442\u0438\u0432\u043d\u0430\u044f \u0432\u0435\u0442\u043a\u0430.`;
    $("chatgpt-import").disabled=!result.conversations;
  }catch(e){chatgptImportData="";chatgptImportPreview=null;$("chatgpt-status").textContent=e.message;}
  finally{button.disabled=false;}
};
$("chatgpt-import").onclick=async()=>{
  if(!chatgptImportData||!chatgptImportPreview)return;
  const preview=chatgptImportPreview;
  if(!confirm(`\u0418\u043c\u043f\u043e\u0440\u0442\u0438\u0440\u043e\u0432\u0430\u0442\u044c ${preview.conversations} \u0447\u0430\u0442\u043e\u0432 \u0438 ${preview.messages} \u0441\u043e\u043e\u0431\u0449\u0435\u043d\u0438\u0439? \u0421\u0443\u0449\u0435\u0441\u0442\u0432\u0443\u044e\u0449\u0438\u0435 \u0447\u0430\u0442\u044b \u043d\u0435 \u0431\u0443\u0434\u0443\u0442 \u043f\u0435\u0440\u0435\u0437\u0430\u043f\u0438\u0441\u0430\u043d\u044b, \u0434\u0443\u0431\u043b\u0438\u043a\u0430\u0442\u044b \u0431\u0443\u0434\u0443\u0442 \u043f\u0440\u043e\u043f\u0443\u0449\u0435\u043d\u044b. \u041f\u0440\u043e\u0434\u043e\u043b\u0436\u0438\u0442\u044c?`))return;
  const button=$("chatgpt-import");button.disabled=true;$("chatgpt-preview").disabled=true;
  $("chatgpt-status").textContent="\u0418\u043c\u043f\u043e\u0440\u0442\u0438\u0440\u0443\u044e \u0438\u0441\u0442\u043e\u0440\u0438\u044e...";
  try{
    const result=await api("/api/import/chatgpt","POST",{data:chatgptImportData});
    $("chatgpt-status").textContent=`\u0418\u043c\u043f\u043e\u0440\u0442\u0438\u0440\u043e\u0432\u0430\u043d\u043e: ${result.imported_chats} \u0447\u0430\u0442\u043e\u0432, ${result.imported_messages} \u0441\u043e\u043e\u0431\u0449\u0435\u043d\u0438\u0439. \u041f\u0440\u043e\u043f\u0443\u0449\u0435\u043d\u043e \u0434\u0443\u0431\u043b\u0438\u043a\u0430\u0442\u043e\u0432: ${result.skipped_chats}. \u0418\u0437\u043c\u0435\u043d\u0451\u043d\u043d\u044b\u0435 \u044d\u043a\u0441\u043f\u043e\u0440\u0442\u044b \u043f\u0440\u043e\u043f\u0443\u0449\u0435\u043d\u044b: ${result.changed_exports}. \u0412\u043b\u043e\u0436\u0435\u043d\u0438\u0439-\u043c\u0430\u0440\u043a\u0435\u0440\u043e\u0432: ${result.attachment_placeholders}. \u0421\u043e\u0437\u0434\u0430\u043d\u0430 \u043a\u043e\u043f\u0438\u044f: ${result.backup}.`;
    chatgptImportData="";chatgptImportPreview=null;
    setTimeout(()=>window.location.reload(),1200);
  }catch(e){$("chatgpt-status").textContent=e.message;button.disabled=false;$("chatgpt-preview").disabled=false;}
};
$("image-strength").oninput=()=>$("image-strength-value").textContent=$("image-strength").value+"%";
$("image-open").onclick=()=>$("image-dialog").showModal();
$("image-close").onclick=()=>$("image-dialog").close();
$("image-generate").onclick=async()=>{
  const prompt=$("image-prompt").value.trim();
  if(!prompt){$("image-status").textContent="Опиши изображение.";return;}
  const button=$("image-generate");button.disabled=true;button.textContent="Создаю…";
  $("image-status").textContent="Запускаю локальный генератор. Первый запуск может занять несколько минут.";
  $("image-result").replaceChildren();
  try{
    const referenceFile=$("image-reference").files?.[0]||null;
    if(referenceFile&&referenceFile.size>8*1024*1024)throw new Error("Референс больше 8 МБ.");
    const referenceData=referenceFile?await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(",")[1]);reader.onerror=()=>reject(new Error("Не удалось прочитать референс"));reader.readAsDataURL(referenceFile);}):"";
    const result=await api("/api/image/generate","POST",{
      prompt,negative:$("image-negative").value,
      width:Number($("image-width").value),height:Number($("image-height").value),
      steps:Number($("image-steps").value),reference:referenceData,
      reference_extension:referenceFile?"."+referenceFile.name.split(".").pop().toLowerCase():".png",
      denoise:Number($("image-strength").value)/100
    });
    const img=document.createElement("img");img.alt="Изображение, созданное EIDRUM";img.src="data:image/png;base64,"+result.data;
    const info=document.createElement("div");info.className="image-info";info.textContent=result.model+" · "+result.width+"×"+result.height;
    const download=document.createElement("a");download.className="image-download";download.textContent="Сохранить PNG";download.href=img.src;download.download="EIDRUM-"+result.filename;
    $("image-result").append(img,info,download);$("image-status").textContent=result.used_reference?"Готово. Референс обработан, результат сохранён локально.":"Готово. Файл сохранён локально.";
  }catch(e){$("image-status").textContent=e.message;}
  finally{button.disabled=false;button.textContent="Создать";}
};
let documentCursor=null,documentRequest=0,documentTimer=null;
async function openDocuments(query="",all=false){
  if(busy)return;
  if($("memory-dialog").open)$("memory-dialog").close();
  projectOptions($("document-project"),{all:true});
  $("document-project").value=all?"all":projectValue(activeProject());
  $("document-query").value=query;
  if(!$("documents-dialog").open)$("documents-dialog").showModal();
  await loadDocuments();
}
$("documents-open").onclick=()=>openDocuments();
$("documents-close").onclick=()=>$("documents-dialog").close();
$("document-project").onchange=()=>loadDocuments();
$("document-query").oninput=()=>{clearTimeout(documentTimer);documentTimer=setTimeout(()=>loadDocuments(),220);};
$("documents-dialog").querySelector("form").onsubmit=e=>{e.preventDefault();clearTimeout(documentTimer);loadDocuments();};
$("documents-more").onclick=()=>loadDocuments(true);
function documentScope(item){
  if(item.recall_scope==null)return "Старая история: область не подтверждена";
  if(item.recall_scope<0)return "Только исходный чат";
  if(item.recall_scope===0)return "Общая";
  return "Личная · "+(personaProfiles.find(p=>p.id===item.recall_scope)?.name||("NPC #"+item.recall_scope));
}
async function loadDocuments(append=false){
  const request=++documentRequest;
  const list=$("documents-list"),selected=$("document-project").value;
  if(!append){documentCursor=null;list.replaceChildren();}
  $("documents-more").disabled=true;
  try{
    const params=new URLSearchParams({q:$("document-query").value.trim()});
    if(selected!=="all")params.set("project_id",selected);
    if(append&&documentCursor)params.set("before",String(documentCursor));
    const data=await api("/api/documents?"+params.toString());
    if(request!==documentRequest)return;
    for(const item of data.documents)list.append(documentCard(item));
    documentCursor=data.next_before;
    $("documents-more").hidden=!documentCursor;
    $("documents-status").textContent=list.children.length?("Показано документов: "+list.children.length):"Документы не найдены.";
  }catch(e){if(request===documentRequest)$("documents-status").textContent=e.message;}
  finally{if(request===documentRequest)$("documents-more").disabled=false;}
}
function documentCard(item){
  const card=document.createElement("article");card.className="memory-item";
  const name=document.createElement("strong");name.textContent="#"+item.id+" · "+item.filename;
  const meta=document.createElement("p");meta.className="memory-help";
  meta.textContent=projectName(item.project_id)+" · "+documentScope(item)+" · "+new Date(item.created*1000).toLocaleDateString("ru-RU")+
    " · "+(item.characters||0).toLocaleString("ru-RU")+" символов · "+item.passages+" фрагм."+
    (!item.recall_enabled?" · межчатовый поиск выключен":"");
  const warning=document.createElement("p");warning.className="memory-help";warning.textContent=item.extraction_warning||"";warning.hidden=!warning.textContent;
  const actions=document.createElement("div");actions.className="memory-actions";
  const preview=document.createElement("button");preview.type="button";preview.textContent="Текст";preview.disabled=!item.characters;
  const pane=document.createElement("div");pane.className="document-preview";pane.hidden=true;
  const text=document.createElement("pre");const progress=document.createElement("p");progress.className="memory-help";
  const next=document.createElement("button");next.type="button";next.textContent="Следующие 16 000 символов";
  const first=document.createElement("button");first.type="button";first.textContent="В начало";
  pane.append(progress,text,first,next);let offset=0;
  async function loadText(start){
    try{
      const data=await api("/api/documents/"+item.id+"/text?offset="+start);
      text.textContent=data.content;progress.textContent="Символы "+(data.offset+1)+"–"+(data.offset+data.content.length)+" из "+data.total;
      offset=data.next_offset;next.hidden=offset==null;first.hidden=start===0;pane.hidden=false;
    }catch(e){$("documents-status").textContent=e.message;}
  }
  preview.onclick=()=>{if(!pane.hidden)pane.hidden=true;else loadText(0);};
  next.onclick=()=>loadText(offset??0);first.onclick=()=>loadText(0);
  const download=document.createElement("button");download.type="button";download.textContent="Оригинал";
  download.onclick=async()=>{
    try{
      const response=await fetch("/api/documents/"+item.id+"/original",{headers:{"X-Eidrum-Token":token}});
      if(!response.ok)throw new Error((await response.json()).error||"Файл недоступен");
      const url=URL.createObjectURL(await response.blob()),link=document.createElement("a");
      link.href=url;link.download=item.filename;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
    }catch(e){$("documents-status").textContent=e.message;}
  };
  const chat=document.createElement("button");chat.type="button";chat.textContent="Исходный чат";
  chat.onclick=()=>{$("documents-dialog").close();loadChat(item.chat_id);};
  const toggle=document.createElement("button");toggle.type="button";toggle.textContent=item.recall_enabled?"Исключить из межчатовой памяти":"Вернуть в межчатовую память";
  toggle.disabled=!item.characters;
  toggle.onclick=async()=>{
    const enabled=!item.recall_enabled;
    if(!confirm(enabled?"Разрешить поиск по файлу из совместимых чатов? Исходная область памяти сообщения не изменится.":"Исключить файл из межчатового поиска? Оригинал и история сохранятся, ранее полученные ответы не изменятся."))return;
    toggle.disabled=true;
    try{await api("/api/documents/"+item.id+"/recall","POST",{confirm:true,enabled});await loadDocuments();}
    catch(e){$("documents-status").textContent=e.message;toggle.disabled=false;}
  };
  const extract=document.createElement("button");extract.type="button";extract.textContent="Переизвлечь текст";extract.disabled=item.mime?.startsWith("image/");
  extract.onclick=async()=>{
    if(!confirm("Заново извлечь текст из оригинала? Векторный индекс этого документа перестроится; файл останется неизменным."))return;
    extract.disabled=true;
    try{await api("/api/documents/"+item.id+"/reextract","POST",{confirm:true});await loadDocuments();}
    catch(e){$("documents-status").textContent=e.message;extract.disabled=false;}
  };
  actions.append(preview,download,chat,toggle,extract);card.append(name,meta,warning,actions,pane);return card;
}
let summaryCursor=null,summaryRequest=0,summaryTimer=null,summaryEnabled=true;
$("summaries-open").onclick=async()=>{
  $("memory-dialog").close();
  projectOptions($("summary-project"),{all:true});$("summary-project").value=projectValue(activeProject());
  $("summary-query").value="";$("summaries-dialog").showModal();await loadSummaries();
};
$("summaries-close").onclick=()=>$("summaries-dialog").close();
$("summaries-refresh").onclick=()=>loadSummaries();
$("summary-project").onchange=$("summary-level").onchange=()=>loadSummaries();
$("summary-query").oninput=()=>{clearTimeout(summaryTimer);summaryTimer=setTimeout(()=>loadSummaries(),220);};
$("summaries-dialog").querySelector("form").onsubmit=e=>{e.preventDefault();clearTimeout(summaryTimer);loadSummaries();};
$("summaries-more").onclick=()=>loadSummaries(true);
function renderSummaryStatus(status){
  summaryEnabled=!!status.enabled;
  $("summaries-toggle").textContent=summaryEnabled?"Приостановить конспекты":"Включить конспекты";
  $("summaries-toggle").disabled=false;
  $("summaries-status").textContent=(summaryEnabled?"Включены":"Выключены")+" · Обработано сообщений: "+status.covered+
    " · Блоков: "+status.blocks+" · Сводок: "+status.rollups+
    (status.waiting?" · Очередь: "+status.waiting:"")+(status.dirty_chats?" · Перестроение чатов: "+status.dirty_chats:"")+
    (status.error?" · "+status.error:"");
}
$("summaries-toggle").onclick=async()=>{
  $("summaries-toggle").disabled=true;
  try{await api("/api/memory/summaries","POST",{enabled:!summaryEnabled});await loadSummaries();}
  catch(e){$("summaries-status").textContent=e.message;$("summaries-toggle").disabled=false;}
};
$("summaries-rebuild").onclick=async()=>{
  if(!confirm("Удалить производные конспекты и построить заново? Оригинальные сообщения, файлы и факты сохранятся."))return;
  $("summaries-rebuild").disabled=true;
  try{await api("/api/memory/summaries","POST",{rebuild:true,confirm:true});await loadSummaries();}
  catch(e){$("summaries-status").textContent=e.message;}finally{$("summaries-rebuild").disabled=false;}
};
async function loadSummaries(append=false){
  const request=++summaryRequest,list=$("summaries-list");
  if(!append){summaryCursor=null;list.replaceChildren();}
  $("summaries-more").disabled=true;
  try{
    const params=new URLSearchParams({q:$("summary-query").value.trim(),all:$("summary-level").value==="all"?"1":"0"});
    if($("summary-project").value!=="all")params.set("project_id",$("summary-project").value);
    if(append&&summaryCursor)params.set("before",String(summaryCursor));
    const data=await api("/api/memory/summaries?"+params.toString());
    if(request!==summaryRequest)return;
    renderSummaryStatus(data.status);
    for(const node of data.summaries){
      const item=document.createElement("article");item.className="memory-item";
      const head=document.createElement("strong");head.textContent=(node.level?"Сводка · уровень "+node.level:"Блок реплик")+" · "+node.message_count+" сообщений";
      const meta=document.createElement("p");meta.className="memory-help";
      const date=t=>new Date(t*1000).toLocaleDateString("ru-RU");
      meta.textContent=projectName(node.project_id)+" · "+documentScope({recall_scope:node.scope})+" · "+date(node.first_created)+" — "+date(node.last_created);
      item.append(head,meta);
      for(const entry of node.entries){
        const row=document.createElement("div");row.className="summary-entry";
        const label=document.createElement("button");label.type="button";label.className="secondary";
        label.textContent=(entry.role==="user"?"Пользователь":entry.speaker||"Ассистент")+" · #"+entry.message_id;
        label.onclick=()=>openSummarySource(node.chat_id,entry.message_id);
        const quote=document.createElement("p");quote.textContent=entry.text;
        if(entry.hint){const hint=document.createElement("span");hint.className="memory-help";hint.textContent="Ориентир: "+entry.hint;row.append(hint);}
        row.append(label,quote);item.append(row);
      }
      list.append(item);
    }
    summaryCursor=data.next_before;$("summaries-more").hidden=!summaryCursor;
    if(!list.children.length){const empty=document.createElement("p");empty.className="memory-help";empty.textContent="Конспектов пока нет. Блок формируется после 16 реплик.";list.append(empty);}
  }catch(e){if(request===summaryRequest)$("summaries-status").textContent=e.message;}
  finally{if(request===summaryRequest)$("summaries-more").disabled=false;}
}
$("recall-adopt").onclick=async()=>{
  if(!current?.legacy_recall_count)return;
  const scope=current.memory_mode==="shared"?"общую":("личную ("+current.persona_name+")");
  if(!confirm("Старые сообщения не имеют сохранённой области доступа. Разрешить поиск по ним из других чатов через "+scope+" память? Если здесь обсуждалось личное с другими персонажами, лучше оставить историю как есть."))return;
  try{
    const result=await api("/api/chats/"+current.id+"/recall","POST",{confirm:true});
    current=await api("/api/chats/"+current.id);
    await renderMemory();memoryStatus("Подключено старых сообщений: "+result.included+".");
  }catch(e){memoryStatus(e.message);}
};
$("recall-adopt-all").onclick=async()=>{
  if(!confirm("Подключить все старые сообщения с неизвестной областью доступа к текущим режимам их чатов? Чаты с отключённой памятью останутся закрыты. Если раньше ты менял персонажей или режимы памяти, некоторые старые личные сообщения могут стать общими. В таком случае подключай нужные чаты отдельно."))return;
  try{
    const result=await api("/api/memory/recall","POST",{confirm:true});
    if(current)current=await api("/api/chats/"+current.id);
    await renderMemory();memoryStatus("Подключено старых сообщений: "+result.included+".");
  }catch(e){memoryStatus(e.message);}
};
$("memory-add").onclick=async()=>{
  const content=$("memory-content").value.trim(),category=$("memory-category").value.trim()||"Общее";
  const scope=$("memory-scope").value;
  if(scope==="all"||$("memory-project").value==="all"){memoryStatus("Выбери область памяти и проект.");return;}
  if(!content){memoryStatus("Сначала напиши, что нужно запомнить.");return;}
  try{
    const fact_key=$("memory-key").value.trim();
    if(fact_key&&!confirm("Сохранить факт с ключом «"+fact_key+"»? Если он уже существует в выбранной области, предыдущая версия уйдёт в историю."))return;
    await api("/api/memory","POST",{content,category,fact_key,persona_id:scope==="shared"?null:Number(scope),project_id:projectId($("memory-project").value)});
    $("memory-key").value="";$("memory-state").value="active";
    $("memory-content").value="";await renderMemory();memoryStatus("Факт сохранён в выбранной области.");
  }catch(e){memoryStatus(e.message);}
};

function renderPendingFiles(){
  const box=$("pending-attachments");box.replaceChildren();
  pendingFiles.forEach((file,index)=>{
    const chip=document.createElement("span");chip.className="pending-file";chip.textContent=file.name;
    const remove=document.createElement("button");remove.type="button";remove.textContent="×";remove.setAttribute("aria-label","Убрать "+file.name);
    remove.onclick=()=>{pendingFiles.splice(index,1);renderPendingFiles();controls();};chip.append(remove);box.append(chip);
  });
}

async function toggleRecording(){
  if(recorder&&recorder.state==="recording"){recorder.stop();return;}
  if(!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder){notice("Запись с микрофона не поддерживается этим окном.");return;}
  try{
    const stream=await navigator.mediaDevices.getUserMedia({audio:true});
    recordingChunks=[];
    const mime=MediaRecorder.isTypeSupported("audio/webm;codecs=opus")?"audio/webm;codecs=opus":"audio/webm";
    recorder=new MediaRecorder(stream,{mimeType:mime});
    recorder.ondataavailable=e=>{if(e.data.size)recordingChunks.push(e.data);};
    recorder.onstop=async()=>{
      stream.getTracks().forEach(track=>track.stop());
      $("voice-record").textContent="● Голос";$("voice-record").classList.remove("recording");
      try{
        const blob=new Blob(recordingChunks,{type:recorder.mimeType||"audio/webm"});
        const dataUrl=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(",")[1]);reader.onerror=()=>reject(new Error("Не удалось прочитать аудио"));reader.readAsDataURL(blob);});
        notice("Распознаю речь локально…");
        const result=await api("/api/voice/transcribe","POST",{data:dataUrl,mime:blob.type||"audio/webm"});
        $("prompt").value=($("prompt").value?$("prompt").value+" ":"")+result.text;
        notice(result.text?"Распознано · "+(result.language||"язык не определён"):"Речь не распознана.");
        controls();$("prompt").focus();
      }catch(e){notice(e.message);}
    };
    recorder.start();$("voice-record").textContent="■ Стоп";$("voice-record").classList.add("recording");notice("Запись идёт… Нажми «Стоп», когда закончишь.");
  }catch(e){notice("Нет доступа к микрофону: "+e.message);}
}

let voiceModeActive=false,voiceModeStream=null,voiceModeContext=null,voiceModeAnalyser=null,voiceModeTimer=null,voiceModeRecorder=null,voiceModeChunks=[],voiceModeHeard=false,voiceModeSilenceAt=0,voiceModeStartedAt=0;
function voiceModeCleanup(){
  voiceModeActive=false;
  if(voiceModeTimer){clearInterval(voiceModeTimer);voiceModeTimer=null;}
  if(voiceModeRecorder&&voiceModeRecorder.state!=="inactive")try{voiceModeRecorder.stop();}catch(e){}
  voiceModeRecorder=null;
  if(voiceModeStream){voiceModeStream.getTracks().forEach(track=>track.stop());voiceModeStream=null;}
  if(voiceModeContext){voiceModeContext.close().catch(()=>{});voiceModeContext=null;}
  if("speechSynthesis" in window)speechSynthesis.cancel();
  $("voice-mode").textContent="◉ Диалог";$("voice-mode").classList.remove("recording");
}
function voiceModeStartSegment(){
  if(!voiceModeActive||busy||!voiceModeStream)return;
  try{
    const mime=MediaRecorder.isTypeSupported("audio/webm;codecs=opus")?"audio/webm;codecs=opus":"audio/webm";
    voiceModeRecorder=new MediaRecorder(voiceModeStream,{mimeType:mime});voiceModeChunks=[];voiceModeHeard=false;voiceModeSilenceAt=0;voiceModeStartedAt=Date.now();
    voiceModeRecorder.ondataavailable=e=>{if(e.data.size)voiceModeChunks.push(e.data);};
    voiceModeRecorder.onstop=async()=>{
      if(!voiceModeActive)return;
      const blob=new Blob(voiceModeChunks,{type:voiceModeRecorder?.mimeType||"audio/webm"});
      try{
        if(voiceModeHeard&&blob.size){
          const data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(",")[1]);reader.onerror=()=>reject(new Error("Не удалось прочитать аудио"));reader.readAsDataURL(blob);});
          notice("Распознаю речь локально…");
          const result=await api("/api/voice/transcribe","POST",{data,mime:blob.type||"audio/webm"});
          if(result.text&&voiceModeActive){
            $("prompt").value=result.text;notice("Распознано: "+result.text);const sent=await send();
            if(sent&&voiceModeActive){
              const reply=current?.messages?.slice().reverse().find(item=>item.role==="assistant")?.content||"";
              if(reply&&"speechSynthesis" in window){
                const utterance=new SpeechSynthesisUtterance(reply);utterance.lang="ru-RU";
                const voice=speechSynthesis.getVoices().find(item=>item.lang.toLowerCase().startsWith("ru"));if(voice)utterance.voice=voice;
                utterance.onend=()=>{if(voiceModeActive){notice("Слушаю…");voiceModeStartSegment();}};
                utterance.onerror=()=>{if(voiceModeActive)voiceModeStartSegment();};
                speechSynthesis.speak(utterance);notice("Озвучиваю ответ…");return;
              }
            }
          }
        }
      }catch(e){notice("Голосовой режим: "+e.message);}
      if(voiceModeActive)voiceModeStartSegment();
    };
    voiceModeRecorder.start(200);$("voice-mode").textContent="■ Стоп";$("voice-mode").classList.add("recording");notice("Слушаю…");
  }catch(e){notice("Не удалось начать запись: "+e.message);voiceModeCleanup();}
}
async function toggleVoiceMode(){
  if(voiceModeActive){voiceModeCleanup();notice("Голосовой диалог остановлен.");return;}
  if(!online){notice("Для голосового диалога нужна запущенная локальная модель Ollama.");return;}
  if(!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder){notice("Запись с микрофона не поддерживается.");return;}
  try{
    voiceModeStream=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true}});
    voiceModeContext=new AudioContext();voiceModeAnalyser=voiceModeContext.createAnalyser();voiceModeAnalyser.fftSize=1024;
    voiceModeContext.createMediaStreamSource(voiceModeStream).connect(voiceModeAnalyser);
    voiceModeActive=true;voiceModeStartSegment();
    const samples=new Uint8Array(voiceModeAnalyser.fftSize);
    voiceModeTimer=setInterval(()=>{
      if(!voiceModeActive||!voiceModeRecorder||voiceModeRecorder.state!=="recording")return;
      voiceModeAnalyser.getByteTimeDomainData(samples);
      let sum=0;for(const value of samples){const n=(value-128)/128;sum+=n*n;}
      const rms=Math.sqrt(sum/samples.length),now=Date.now();
      if(rms>0.018){voiceModeHeard=true;voiceModeSilenceAt=0;}
      else if(voiceModeHeard&&!voiceModeSilenceAt)voiceModeSilenceAt=now;
      if((voiceModeHeard&&voiceModeSilenceAt&&now-voiceModeSilenceAt>1100)||now-voiceModeStartedAt>15000){
        if(voiceModeRecorder.state==="recording")voiceModeRecorder.stop();
      }
    },100);
  }catch(e){voiceModeCleanup();notice("Нет доступа к микрофону: "+e.message);}
}
$("voice-mode").onclick=toggleVoiceMode;

$("voice-record").onclick=toggleRecording;
$("attach").onclick=()=>$("file-input").click();
$("file-input").onchange=()=>{
  const incoming=Array.from($("file-input").files||[]);
  for(const file of incoming){
    if(file.size>8*1024*1024){notice("Файл "+file.name+" больше 8 МБ.");continue;}
    if(pendingFiles.length>=8){notice("За один запрос можно прикрепить не более 8 файлов.");break;}
    if(!pendingFiles.some(existing=>existing.name===file.name&&existing.size===file.size))pendingFiles.push(file);
  }
  $("file-input").value="";renderPendingFiles();controls();
};
$("new").onclick=()=>newChat();
$("new-character").onchange=()=>{
  if(!current){$("models").value=characterModel(selectedNewCharacter(),$("models").value);}
  controls();
};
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
function personaStatus(value=""){$("persona-status").textContent=value;}
function updateCharacterSelector(preferredId=null){
  const select=$("new-character");
  const old=Number(select.value);
  select.replaceChildren();
  for(const item of personaProfiles)select.add(new Option(item.name,item.id));
  const choice=personaProfiles.find(item=>item.id===(preferredId??old))||personaProfiles.find(item=>item.is_default);
  if(choice)select.value=String(choice.id);
}
function profileEditor(profile){
  selectedPersonaId=profile?.id??null;
  $("persona-profile").value=profile?String(profile.id):"";
  $("persona-name").value=profile?.name||"";
  $("persona-name").readOnly=!!profile?.is_default;
  $("persona").value=profile?.persona||"";
  const model=$("persona-model");
  model.replaceChildren(new Option("Модель чата",""));
  for(const name of models)model.add(new Option(name,name));
  if(profile?.model&&!models.includes(profile.model))model.add(new Option(profile.model+" (не установлена)",profile.model));
  model.value=profile?.model||"";
  $("persona-memory-mode").value=profile?.memory_mode||"personal";
  $("persona-delete").disabled=!profile||!!profile.is_default;
  $("default-persona").disabled=!profile?.is_default;
  $("persona-apply").disabled=!profile||!current;
  $("persona-chat").disabled=!profile;
  personaStatus();
}
async function loadPersonaProfiles(preferredId=null,newSelectionId=null){
  const data=await api("/api/personas");personaProfiles=data.personas||[];
  const defaultProfile=personaProfiles.find(item=>item.is_default);
  if(defaultProfile){defaultPersonaId=defaultProfile.id;defaultPersonaName=defaultProfile.name;}
  updateCharacterSelector(newSelectionId);
  const select=$("persona-profile");select.replaceChildren(new Option("＋ Новый персонаж",""));
  for(const item of personaProfiles)select.add(new Option(item.name,item.id));
  profileEditor(personaProfiles.find(item=>item.id===preferredId)||defaultProfile||null);
  controls();
}
function savedEditorProfile(){
  const profile=personaProfiles.find(item=>item.id===selectedPersonaId);
  if(!profile){personaStatus("Сначала сохрани нового персонажа.");return null;}
  if(profile.name!==$("persona-name").value.trim()||profile.persona!==$("persona").value.trim()||profile.model!==$("persona-model").value||profile.memory_mode!==$("persona-memory-mode").value){
    personaStatus("Сначала сохрани изменения профиля.");return null;
  }
  return profile;
}
$("settings").onclick=async()=>{
  try{
    await loadPersonaProfiles(current?.persona_profile_id??selectedNewCharacter()?.id);
    $("persona-dialog").showModal();
  }catch(e){notice(e.message);}
};
$("close-settings").onclick=()=>$("persona-dialog").close();
$("persona-profile").onchange=()=>profileEditor(personaProfiles.find(item=>item.id===Number($("persona-profile").value))||null);
$("persona-new").onclick=()=>{profileEditor(null);$("persona-name").focus();};
$("default-persona").onclick=()=>{
  if(selectedPersonaId!==defaultPersonaId)return;
  $("persona").value=defaultPersona;
  $("persona-model").value="";
  $("persona-memory-mode").value="shared";
  personaStatus("Базовый профиль EIDRUM восстановлен в редакторе. Сохрани профиль, чтобы применить изменения.");
};
$("persona-save").onclick=async()=>{
  const name=$("persona-name").value.trim(),persona=$("persona").value.trim(),model=$("persona-model").value,memory_mode=$("persona-memory-mode").value;
  if(!name||!persona){personaStatus("Укажи название и инструкцию персонажа.");return;}
  const button=$("persona-save");button.disabled=true;
  try{
    const saved=selectedPersonaId
      ? await api("/api/personas/"+selectedPersonaId,"PATCH",{name,persona,model,memory_mode})
      : await api("/api/personas","POST",{name,persona,model,memory_mode});
    await loadPersonaProfiles(saved.id,saved.id);personaStatus("Профиль сохранён локально.");
  }catch(e){personaStatus(e.message);}
  finally{button.disabled=false;}
};
$("persona-delete").onclick=async()=>{
  const profile=personaProfiles.find(item=>item.id===selectedPersonaId);
  if(!profile||profile.is_default)return;
  if(!confirm("Удалить сохранённый профиль? Уже созданные чаты не изменятся."))return;
  try{await api("/api/personas/"+profile.id,"DELETE",{});await loadPersonaProfiles(defaultPersonaId);personaStatus("Профиль удалён.");}
  catch(e){personaStatus(e.message);}
};
$("persona-apply").onclick=async()=>{
  const profile=savedEditorProfile();
  if(!current||!profile)return;
  try{
    const model=characterModel(profile,current.model);
    current=await api("/api/chats/"+current.id,"PATCH",{persona_profile_id:profile.id,model});
    populateModels();await syncChats();controls();
    $("persona-dialog").close();notice("Теперь с тобой разговаривает "+current.persona_name+".");
  }catch(e){personaStatus(e.message);}
};
$("persona-chat").onclick=async()=>{
  const profile=savedEditorProfile();
  if(!profile)return;
  updateCharacterSelector(profile.id);
  $("persona-dialog").close();
  await newChat(profile);
};
(async()=>{
  try{
    const data=await api("/api/bootstrap");
    token=data.token; defaultPersona=data.default_persona; defaultPersonaId=data.default_persona_id; defaultPersonaName=data.default_persona_name; chats=data.chats; projects=data.projects||[];syncProjectOptions();
    await refreshModels();await loadPersonaProfiles(defaultPersonaId,defaultPersonaId);
    try{await loadModelRouting();}catch(e){notice(e.message);}
    renderMessages([]);
    if(chats.length)await loadChat(chats[0].id);
    controls();
  }catch(e){notice(e.message);}
})();
