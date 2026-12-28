// Separate, authenticated outbound bridge. No chat data is persisted at the edge.
const MAX_BODY=256*1024, MAX_BYTES=8*1024*1024, MAX_PENDING=4;
const COOKIE="__Host-eidrum";
const encoder=new TextEncoder();
const CSP="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; font-src 'self'; worker-src 'self'; manifest-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'";
const security={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff","X-Frame-Options":"DENY","Referrer-Policy":"no-referrer","Content-Security-Policy":CSP,"Permissions-Policy":"camera=(), microphone=(), geolocation=()"};
const json=(status,data,extra={})=>new Response(JSON.stringify(data),{status,headers:{...security,"Content-Type":"application/json; charset=utf-8",...extra}});
const error=(status,message)=>json(status,{error:message});
function equal(a,b){if(typeof a!=="string"||typeof b!=="string"||a.length!==b.length)return false;let d=0;for(let i=0;i<a.length;i++)d|=a.charCodeAt(i)^b.charCodeAt(i);return d===0;}
function secret(s){return typeof s==="string"&&s.length>=43;}
function pairValid(key,env){const exp=Number(env.EIDRUM_PAIR_EXPIRES);return secret(env.EIDRUM_PAIR_KEY)&&secret(env.EIDRUM_UI_KEY)&&Number.isSafeInteger(exp)&&exp>Math.floor(Date.now()/1000)&&equal(key,env.EIDRUM_PAIR_KEY)&&!equal(key,env.EIDRUM_UI_KEY);}
function agentAuth(req,env){return secret(env.EIDRUM_AGENT_KEY)&&equal(req.headers.get("Authorization"),"Bearer "+env.EIDRUM_AGENT_KEY);}
function hex(bytes){return Array.from(new Uint8Array(bytes),b=>b.toString(16).padStart(2,"0")).join("");}
async function signature(key,value){const k=await crypto.subtle.importKey("raw",encoder.encode(key),{name:"HMAC",hash:"SHA-256"},false,["sign"]);return hex(await crypto.subtle.sign("HMAC",k,encoder.encode("eidrum-session:"+value)));}
async function authorized(req,env){
 if(!secret(env.EIDRUM_UI_KEY))return false;
 const cookie=(req.headers.get("Cookie")||"").split(";").map(v=>v.trim()).find(v=>v.startsWith(COOKIE+"="));
 if(!cookie)return false;
 const [expiry,nonce,sig,...extra]=cookie.slice(COOKIE.length+1).split(".");
 if(extra.length||!/^[0-9]{10}$/.test(expiry||"")||!/^[a-f0-9]{32}$/.test(nonce||"")||!/^[a-f0-9]{64}$/.test(sig||""))return false;
 if(Number(expiry)<=Math.floor(Date.now()/1000)||Number(expiry)>Math.floor(Date.now()/1000)+7*86400)return false;
 return equal(sig,await signature(env.EIDRUM_UI_KEY,expiry+"."+nonce));
}
function cookie(value,age){return COOKIE+"="+value+"; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age="+age;}
export function permitted(method,path){
 if(method==="GET")return ["/api/bootstrap","/api/models","/api/personas","/api/projects"].includes(path)||/^\/api\/chats\/[a-f0-9]{32}$/.test(path);
 if(method==="POST")return path==="/api/chats"||/^\/api\/chats\/[a-f0-9]{32}\/send$/.test(path);
 if(method==="PATCH")return /^\/api\/chats\/[a-f0-9]{32}$/.test(path);
 return false;
}
function sameOrigin(req,url,strict){const origin=req.headers.get("Origin");return (strict?origin===url.origin:origin===null||origin===url.origin)&&req.headers.get("Sec-Fetch-Site")!=="cross-site";}
async function body(req,limit){
 if((req.headers.get("Content-Type")||"").split(";")[0]!=="application/json"||!req.body)throw Error("body");
 const reader=req.body.getReader(), chunks=[];let total=0;
 try{for(;;){const {done,value}=await reader.read();if(done)break;total+=value.byteLength;if(total>limit){await reader.cancel();throw Error("size");}chunks.push(value);}}finally{reader.releaseLock();}
 const bytes=new Uint8Array(total);let offset=0;for(const c of chunks){bytes.set(c,offset);offset+=c.byteLength;}
 const val=JSON.parse(new TextDecoder("utf-8",{fatal:true}).decode(bytes));if(!val||typeof val!=="object"||Array.isArray(val))throw Error("json");return val;
}
function wrap(response){const headers=new Headers(response.headers);for(const [k,v] of Object.entries(security))headers.set(k,v);return new Response(response.body,{status:response.status,headers});}
export default {async fetch(req,env){
 const url=new URL(req.url),path=url.pathname,method=req.method;
 if(path==="/bridge"){
  if(!agentAuth(req,env))return error(401,"Unauthorized");
  if(method!=="GET"||req.headers.get("Upgrade")?.toLowerCase()!=="websocket")return error(426,"WebSocket required");
  return env.EIDRUM_BROKER.get(env.EIDRUM_BROKER.idFromName("primary")).fetch(req);
 }
 if(path==="/auth/login"){
  if(method!=="POST"||!sameOrigin(req,url,true))return error(403,"Недопустимый источник");
  let d;try{d=await body(req,1024);}catch{return error(400,"Некорректный запрос");}
  if(!secret(env.EIDRUM_UI_KEY))return error(401,"Неверный ключ");
  let setup=false;
  if(!equal(d.key,env.EIDRUM_UI_KEY)){
   if(!pairValid(d.key,env))return error(401,"Неверный или просроченный ключ");
   const internal=new Request("https://eidrum.internal/pair",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({key:d.key})});
   const claimed=await env.EIDRUM_BROKER.get(env.EIDRUM_BROKER.idFromName("primary")).fetch(internal);
   if(!claimed.ok)return error(401,"Одноразовый ключ уже использован или просрочен");
   setup=true;
  }
  const expiry=String(Math.floor(Date.now()/1000)+7*86400),nonce=hex(crypto.getRandomValues(new Uint8Array(16)));
  const value=expiry+"."+nonce+"."+await signature(env.EIDRUM_UI_KEY,expiry+"."+nonce);
  return json(200,setup?{ok:true,setupKey:env.EIDRUM_UI_KEY}:{ok:true},{"Set-Cookie":cookie(value,7*86400)});
 }
 if(path==="/auth/logout"){
  if(method!=="POST"||!sameOrigin(req,url,true))return error(403,"Недопустимый источник");
  return json(200,{ok:true},{"Set-Cookie":cookie("",0)});
 }
 if(path==="/auth/status")return json(200,{authenticated:await authorized(req,env)});
 if(path.startsWith("/api/")){
  if(!await authorized(req,env))return error(401,"Войди в EIDRUM");
  if(url.search||!permitted(method,path)||!sameOrigin(req,url,method!=="GET"))return error(403,"Маршрут или источник запрещён");
  let data=null;if(method!=="GET"){try{data=await body(req,MAX_BODY);}catch{return error(400,"Некорректный или слишком большой запрос");}}
  const internal=new Request("https://eidrum.internal/request",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({method,path,body:data})});
  return wrap(await env.EIDRUM_BROKER.get(env.EIDRUM_BROKER.idFromName("primary")).fetch(internal));
 }
 if(!["GET","HEAD"].includes(method)||url.search||!["/","/index.html","/app.js","/style.css","/manifest.webmanifest","/sw.js","/icon.svg","/icon-192.png","/icon-512.png","/inter.woff2"].includes(path))return error(404,"Не найдено");
 return wrap(await env.ASSETS.fetch(req));
}};
function decode(data){const raw=atob(data),bytes=new Uint8Array(raw.length);for(let i=0;i<raw.length;i++)bytes[i]=raw.charCodeAt(i);return bytes;}
export class EidrumBroker {
 constructor(ctx,env){this.ctx=ctx;this.env=env;this.pending=new Map();}
 finish(id,why=null){
  const p=this.pending.get(id);if(!p)return;this.pending.delete(id);clearTimeout(p.timer);clearTimeout(p.deadline);
  if(why){try{p.socket.send(JSON.stringify({id,type:"cancel"}));}catch{}}
  if(!p.started){p.resolve(error(503,why||"Неполный ответ Dude"));return;}
  try{if(why)p.controller.error(new Error(why));else p.controller.close();}catch{}
 }
 arm(id){const p=this.pending.get(id);if(!p)return;clearTimeout(p.timer);p.timer=setTimeout(()=>this.finish(id,"Dude не ответил вовремя"),180000);}
 async fetch(req){
  const path=new URL(req.url).pathname;
  if(path==="/bridge"){
   if(!agentAuth(req,this.env)||req.headers.get("Upgrade")?.toLowerCase()!=="websocket")return error(401,"Unauthorized");
   for(const old of this.ctx.getWebSockets("agent")){this.failSocket(old);try{old.close(1000,"Replaced");}catch{}}
   const [client,server]=Object.values(new WebSocketPair());this.ctx.acceptWebSocket(server,["agent"]);return new Response(null,{status:101,webSocket:client});
  }
  if(path==="/pair"&&req.method==="POST"){
   let d;try{d=await req.json();}catch{return error(400,"Invalid request");}
   if(!pairValid(d.key,this.env))return error(401,"Unauthorized");
   const marker="paired:"+hex(await crypto.subtle.digest("SHA-256",encoder.encode(d.key)));
   const claimed=await this.ctx.storage.transaction(async txn=>{
    if(await txn.get(marker))return false;
    await txn.put(marker,true);return true;
   });
   return claimed?json(200,{ok:true}):error(409,"Already paired");
  }
  if(path!=="/request"||req.method!=="POST")return error(404,"Not found");
  const msg=await req.json();if(!permitted(msg.method,msg.path))return error(403,"Маршрут запрещён");
  const socket=this.ctx.getWebSockets("agent").find(s=>s.readyState===1);
  if(!socket)return error(503,"Dude отключён");
  if(this.pending.size>=MAX_PENDING)return error(503,"Dude занят");
  const id=crypto.randomUUID();
  return new Promise(resolve=>{
   const p={socket,resolve,started:false,total:0,controller:null,deadline:setTimeout(()=>this.finish(id,"Лимит ожидания ответа"),600000)};
   this.pending.set(id,p);this.arm(id);
   try{socket.send(JSON.stringify({id,...msg}));}catch{this.finish(id,"Потеряно соединение с Dude");}
  });
 }
 webSocketMessage(socket,raw){
  if(typeof raw!=="string"||raw.length>100000)return;
  let m;try{m=JSON.parse(raw);}catch{return;}
  const p=this.pending.get(m.id);if(!p||p.socket!==socket)return;
  this.arm(m.id);
  if(m.type==="start"&&!p.started){
   if(![200,201,400,403,404,409,413,415,429,500,503].includes(m.status)||!["application/json","application/x-ndjson"].includes(m.contentType)){this.finish(m.id,"Неожиданный ответ Dude");return;}
   p.started=true;const stream=new ReadableStream({start:c=>p.controller=c,cancel:()=>this.finish(m.id,"Клиент отключился")});
   p.resolve(new Response(stream,{status:m.status,headers:{"Content-Type":m.contentType+"; charset=utf-8","Cache-Control":"no-store"}}));return;
  }
  if(m.type==="data"&&p.started&&typeof m.data==="string"){
   try{const bytes=decode(m.data);p.total+=bytes.length;if(p.total>MAX_BYTES)throw Error("size");p.controller.enqueue(bytes);}catch{this.finish(m.id,"Неполный или слишком большой ответ");}return;
  }
  if(m.type==="end"){this.finish(m.id);return;}
  if(m.type==="error"){this.finish(m.id,"Ошибка локального соединения");}
 }
 failSocket(socket){for(const [id,p] of this.pending)if(p.socket===socket)this.finish(id,"Dude отключён");}
 webSocketClose(socket){this.failSocket(socket);}
 webSocketError(socket){this.failSocket(socket);}
}
