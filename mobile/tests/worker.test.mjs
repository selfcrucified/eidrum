import {webcrypto} from "node:crypto";
globalThis.crypto ??= webcrypto;
import test from "node:test";
import assert from "node:assert/strict";
import worker,{permitted,EidrumBroker} from "../worker.mjs";
const url="https://eidrum.example.test",key="a".repeat(43),name="__Host-eidrum";
let forwarded=0;
const env={EIDRUM_UI_KEY:key,EIDRUM_AGENT_KEY:"b".repeat(43),EIDRUM_BROKER:{idFromName:()=>1,get:()=>({fetch:async r=>{forwarded++;return Response.json(await r.json());}})},ASSETS:{fetch:async()=>new Response("static")}};
function req(path,options={}){return worker.fetch(new Request(url+path,options),env);}
async function login(){const r=await req("/auth/login",{method:"POST",headers:{Origin:url,"Content-Type":"application/json"},body:JSON.stringify({key})});assert.equal(r.status,200);const cookie=r.headers.get("Set-Cookie");assert.match(cookie,/HttpOnly/);assert.match(cookie,/Secure/);assert.match(cookie,/SameSite=Strict/);return cookie.split(";")[0];}
test("private API and agent reject missing credentials",async()=>{assert.equal((await req("/api/bootstrap")).status,401);assert.equal((await req("/bridge")).status,401);});
test("no login with bad key or origin",async()=>{for(const origin of [url,"https://other.invalid"]){const r=await req("/auth/login",{method:"POST",headers:{Origin:origin,"Content-Type":"application/json"},body:JSON.stringify({key:"bad"})});assert.notEqual(r.status,200);}});
test("signed cookie, same-origin and deny list",async()=>{const cookie=await login();assert.equal((await req("/api/bootstrap",{headers:{Cookie:cookie}})).status,200);assert.equal((await req("/api/bootstrap",{headers:{Cookie:cookie.slice(0,-1)+(cookie.endsWith("f")?"e":"f")}})).status,401);assert.equal((await req("/api/chats",{method:"POST",headers:{Cookie:cookie,Origin:"https://other.invalid","Content-Type":"application/json"},body:"{}"})).status,403);assert.equal((await req("/api/tools/launch",{method:"POST",headers:{Cookie:cookie,Origin:url,"Content-Type":"application/json"},body:"{}"})).status,403);assert.equal((await req("/api/backup/export",{headers:{Cookie:cookie}})).status,403);assert.equal((await req("/api/chats",{method:"POST",headers:{Cookie:cookie,Origin:url,"Content-Type":"application/json"},body:"{}"})).status,200);});
test("route parity",()=>{const id="a".repeat(32);assert.ok(permitted("POST","/api/chats/"+id+"/send"));assert.ok(!permitted("POST","/api/agent/tasks"));assert.ok(!permitted("DELETE","/api/chats/"+id));});
test("broker streams authenticated socket data and isolates other sockets",async()=>{let sent;const socket={readyState:1,send:v=>{sent=JSON.parse(v);}},other={};const broker=new EidrumBroker({getWebSockets:()=>[socket]},env);const pending=broker.fetch(new Request("https://eidrum.internal/request",{method:"POST",body:JSON.stringify({method:"GET",path:"/api/bootstrap",body:null})}));await new Promise(r=>setTimeout(r,5));assert.ok(sent.id);const start={id:sent.id,type:"start",status:200,contentType:"application/json"};broker.webSocketMessage(other,JSON.stringify(start));assert.equal(broker.pending.get(sent.id).started,false);broker.webSocketMessage(socket,JSON.stringify(start));const r=await pending;broker.webSocketMessage(socket,JSON.stringify({id:sent.id,type:"data",data:btoa('{"chats":[]}')}));broker.webSocketMessage(socket,JSON.stringify({id:sent.id,type:"end"}));assert.deepEqual(await r.json(),{chats:[]});assert.equal(broker.pending.size,0);});
test("broker handles no local PC",async()=>{const broker=new EidrumBroker({getWebSockets:()=>[]},env);const r=await broker.fetch(new Request("https://eidrum.internal/request",{method:"POST",body:JSON.stringify({method:"GET",path:"/api/bootstrap",body:null})}));assert.equal(r.status,503);});

test("pairing is atomic, expires, and reveals permanent key once",async()=>{
 const code="p".repeat(43),stored=new Map(),pairEnv={...env,EIDRUM_PAIR_KEY:code,EIDRUM_PAIR_EXPIRES:String(Math.floor(Date.now()/1000)+600)};
 // Serialize mock storage transactions as the real Durable Object does.
 let tail=Promise.resolve();
 const storage={transaction(fn){const next=tail.then(()=>fn({get:async k=>stored.get(k),put:async(k,v)=>stored.set(k,v)}));tail=next.catch(()=>{});return next;}};
 const broker=new EidrumBroker({storage,getWebSockets:()=>[]},pairEnv);
 pairEnv.EIDRUM_BROKER={idFromName:()=>1,get:()=>({fetch:r=>broker.fetch(r)})};
 const pair=(value=code,origin=url)=>worker.fetch(new Request(url+"/auth/login",{method:"POST",headers:{Origin:origin,"Content-Type":"application/json"},body:JSON.stringify({key:value})}),pairEnv);
 assert.equal((await pair(code,"https://other.invalid")).status,403);
 assert.equal((await pair("wrong")).status,401);
 const outcomes=await Promise.all([pair(),pair()]);
 assert.deepEqual(outcomes.map(r=>r.status).sort(),[200,401]);
 const successful=outcomes.find(r=>r.ok);assert.equal((await successful.json()).setupKey,key);
 assert.match(successful.headers.get("Set-Cookie"),/HttpOnly/);
 const permanent=await pair(key);assert.equal(permanent.status,200);assert.equal((await permanent.json()).setupKey,undefined);
 pairEnv.EIDRUM_PAIR_KEY="z".repeat(43);pairEnv.EIDRUM_PAIR_EXPIRES=String(Math.floor(Date.now()/1000)-1);
 assert.equal((await pair("z".repeat(43))).status,401);
});
