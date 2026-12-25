/* HX Bureau — Shunt: local, elapsed-time mascot rig for the EIDRUM composer. */
(function(){
'use strict';
const W=1205,H=1306,BODY='#343434',EDGE='#000',FAR='#202020',RED='#DC646E';
const clamp=(v,a=0,b=1)=>Math.max(a,Math.min(b,v));
const smooth=t=>{t=clamp(t);return t*t*(3-2*t)};
const mix=(a,b,t)=>a+(b-a)*t;
const pulse=(t,start,down,hold,up)=>{const x=t-start;return x<0||x>down+hold+up?0:x<down?smooth(x/down):x<down+hold?1:1-smooth((x-down-hold)/up)};
const JUMP=.76, SETTLE=.24, STAGE_RATIO=1.34;
const STATES=Object.freeze({
 idle:'Шунт · готов к разговору',thinking:'Шунт · обдумывает запрос',answering:'Шунт · отвечает',
 reviewing:'Шунт · проверяет ответ',working:'Шунт · работает с инструментами или файлами',
 done:'Шунт · ответ готов',error:'Шунт · ошибка',cancelled:'Шунт · вывод остановлен',offline:'Шунт · модель недоступна'
});
const durations={done:2.1,error:3.3,cancelled:2.1};
function isShunt(profile,defaultId){
 if(!profile)return false;
 const name=String(profile.persona_name??profile.name??'').trim().toLowerCase();
 const id=profile.persona_profile_id??profile.id;
 if(name==='шунт'||name==='shunt')return true;
 return !name&&defaultId!=null&&String(id)===String(defaultId);
}
function frameState(frame){
 if(!frame)return null;
 if(frame.type==='delta')return 'answering';
 if(frame.type==='thinking')return frame.phase==='answer'||frame.phase==='fallback'?'answering':'thinking';
 if(frame.type==='review')return 'reviewing';
 if(frame.type==='tool')return 'working';
 if(frame.type==='done')return 'done';
 if(frame.type==='error')return 'error';
 return null;
}
function expression(state,t,reduced=false){
 const a=reduced?0:t, sin=Math.sin(a*2.7),v={look:0,blink:0,ear:0,tail:0,tilt:0,light:0,nod:0};
 switch(state){
 case 'thinking': Object.assign(v,{look:.90+.20*sin,ear:.38+.20*sin,tilt:.85+.12*sin,tail:.42*Math.sin(a*4.4),light:.12+.10*sin});break;
 case 'answering': Object.assign(v,{look:-.55+.18*sin,ear:.55,tail:.65*Math.sin(a*5),light:.27+.22*Math.sin(a*4.5)});break;
 case 'reviewing': Object.assign(v,{look:.75,blink:.42,ear:.48,tilt:-.60,tail:.18*sin});break;
 case 'working': Object.assign(v,{look:.72*Math.sin(a*4),ear:.3+.3*Math.sin(a*7),tail:.8*Math.sin(a*6.1)});break;
 case 'done': Object.assign(v,{look:-.6*pulse(a,0,.2,1.05,.55),ear:.9*pulse(a,0,.18,.55,.5),nod:Math.sin(a*12)*pulse(a,0,.1,.38,.35),blink:.7*pulse(a,.24,.10,.045,.15),tail:.8*Math.sin(a*8)*pulse(a,0,.15,.4,.7),light:.8*pulse(a,0,.15,.25,.65)});break;
 case 'error': Object.assign(v,{look:1.35,blink:.55,ear:-1.05,tilt:1.15*Math.sin(a*13)*Math.exp(-a*2),tail:.9*Math.sin(a*10)*Math.exp(-a*.55),light:.65*Math.max(0,Math.sin(a*8))});break;
 case 'cancelled': Object.assign(v,{look:.85,blink:.3,ear:-.4,tail:.7*Math.sin(a*9)*Math.exp(-a)});break;
 case 'offline': Object.assign(v,{blink:.57,ear:-.45,look:.6});break;
 }
 if(reduced){v.nod=0;v.tail=0;v.tilt=0;v.ear=0;v.light=0;if(state==='done')v.look=-.45;}
 return v;
}
function jumpPose(age,baseline,size,reduced=false){
 const total=JUMP+SETTLE;
 if(reduced||age>=total)return {y:baseline,sx:1,sy:1,age:Math.max(0,age-total)};
 if(age>=JUMP){
  const q=clamp((age-JUMP)/SETTLE),squash=.13*Math.sin(Math.PI*q);
  return {y:baseline,sx:1+squash*.65,sy:1-squash,age:0};
 }
 const p=clamp(age/JUMP),apex=.69;
 // Launch from entirely behind the field, rise in one arc and accelerate
 // back down onto the border. No paws or body ever cross the input surface.
 const offset=p<apex?mix(1.09,-.19,1-(1-p/apex)**2):mix(-.19,0,((p-apex)/(1-apex))**2);
 const stretch=.075*Math.sin(Math.PI*p);
 return {y:baseline+size*offset,sx:1-stretch*.6,sy:1+stretch,age:0};
}
const eyeData=[
{x:273,y:552,ex:523,ey:498,cover:'M266 545 L524 489 Q534 490 533 506 Q544 567 513 611 Q478 656 405 660 Q308 667 280 601 Q269 577 266 545Z',white:'M284 558 L511 509 Q527 570 484 609 Q448 646 383 646 Q306 645 284 558Z',pupil:455,lower:[294,628,339,658,395,655,473,653,540,603]},
{x:624,y:470,ex:861,ey:417,cover:'M617 461 L862 406 Q870 405 870 421 Q878 486 843 528 Q812 569 748 572 Q650 579 625 505 Q620 492 617 461Z',white:'M636 478 L851 430 Q859 491 817 529 Q789 553 740 556 Q662 560 636 478Z',pupil:755,lower:[642,538,686,571,747,569,823,569,878,512]}
];
const HEAD='M0 480 L205 485 L407 290 L602 236 L892 366 L1205 370 L1205 640 L808 734 L762 759 Q780 816 750 845 Q707 869 637 877 Q637 918 605 941 Q565 965 527 939 Q503 920 500 882 Q411 885 376 851 Q358 830 367 800 L0 820 Z';
const SEAT_BODY='M0 800 L364 800 Q550 835 747 764 L774 805 L787 966 Q874 995 895 1102 L870 1205 L855 1306 H0 Z',SEAT_TAIL='M850 720 H1205 V1210 H820 L835 1130 L861 1060 L884 1040 L885 1020 L866 980 L810 900 L790 850 L790 802 L800 770 Z';
const EAR_L='M0 0 H446 L417 309 L208 520 L0 552 Z',EAR_R='M555 0 H1205 V402 L884 392 L580 267 Z';
const paths=new Map();function shapePath(s){if(!paths.has(s))paths.set(s,new Path2D(s));return paths.get(s)}
function clipDraw(ctx,image,shape){ctx.save();ctx.clip(shapePath(shape));ctx.drawImage(image,0,0,W,H);ctx.restore()}
function head(ctx,image,p,reaction){
 const idle=p.idle, t=idle%13;
 const glance= -23*pulse(t,5.2,.26,1.05,.42)-40*reaction.look;
 const blink=Math.max(pulse(t,1.15,.095,.035,.15),.9*pulse(t,7.83,.11,.015,.15),reaction.blink);
 const earL=.048*pulse(t,3.8,.12,.06,.26)+.08*reaction.ear,earR=-.055*pulse(t,9.3,.14,.08,.28)-.055*reaction.ear;
 ctx.save();
 const run=1-p.q, breath=Math.sin(idle*2.35)*5*p.q;
 ctx.translate(560,805+p.bob+breath-25*run);
 ctx.rotate(.045*run*Math.sin(p.phase*Math.PI*2)+.017*Math.abs(glance/31)-.065*reaction.tilt);
 ctx.scale(1+.035*run,1+.02*run);ctx.translate(-560,-805);
 // Each ear pivots at its base. The head layer covers the joint overlap.
 ctx.save();ctx.translate(290,380);ctx.rotate(earL);ctx.translate(-290,-380);clipDraw(ctx,image,EAR_L);ctx.restore();
 ctx.save();ctx.translate(738,295);ctx.rotate(earR);ctx.translate(-738,-295);clipDraw(ctx,image,EAR_R);ctx.restore();
 clipDraw(ctx,image,HEAD);
 for(const e of eyeData){
  if(Math.abs(glance)>.01){
   ctx.save();ctx.clip(shapePath(e.white));ctx.fillStyle='#E8E8E8';ctx.fillRect(e.x,e.ey-10,300,190);
   const cx=e.pupil+glance,top=e.y+(e.ey-e.y)*(cx-e.x)/(e.ex-e.x)-14;
   ctx.fillStyle=EDGE;ctx.beginPath();ctx.moveTo(cx-20,top);ctx.lineTo(cx+20,top);ctx.lineTo(cx+20,top+66);ctx.quadraticCurveTo(cx+20,top+86,cx,top+86);ctx.quadraticCurveTo(cx-20,top+86,cx-20,top+66);ctx.closePath();ctx.fill();ctx.restore();
  }
  if(blink>0){
   const a=[e.x,e.y],b=[e.ex,e.ey],line=[];
   for(const k of [1/6,1/3,1/2,2/3,5/6])line.push(mix(a[0],b[0],k),mix(a[1],b[1],k));
   const c=line.map((v,i)=>mix(v,e.lower[i],blink));
   ctx.save();ctx.clip(shapePath(e.cover));ctx.fillStyle='#343434';ctx.beginPath();ctx.moveTo(e.x-28,e.y-88);ctx.lineTo(e.ex+28,e.ey-88);ctx.lineTo(e.ex,e.ey);ctx.bezierCurveTo(c[8],c[9],c[6],c[7],c[4],c[5]);ctx.bezierCurveTo(c[2],c[3],c[0],c[1],e.x,e.y);ctx.closePath();ctx.fill();if(blink>.90)ctx.fillRect(e.x-35,e.y-105,320,245);ctx.restore();
   ctx.strokeStyle=EDGE;ctx.lineWidth=9;ctx.lineCap='round';ctx.beginPath();ctx.moveTo(e.x,e.y);ctx.bezierCurveTo(c[0],c[1],c[2],c[3],c[4],c[5]);ctx.bezierCurveTo(c[6],c[7],c[8],c[9],e.ex,e.ey);ctx.stroke();
  }
 }
 ctx.restore();
}
function seatBody(ctx,img,wiggle){
 ctx.save();ctx.translate(835,1120);ctx.rotate(-wiggle*.0008);ctx.translate(-835,-1120);clipDraw(ctx,img,SEAT_TAIL);ctx.restore();
 clipDraw(ctx,img,SEAT_BODY);
}
function draw(ctx,img,{width,height,size,age,state='idle',stateAge=0,reduced=false}){
 ctx.clearRect(0,0,width,height);
 const scale=size/H,baseline=height;
 const p=jumpPose(age,baseline,size,reduced),r=expression(state,stateAge,reduced);
 const idle=reduced?0:p.age;
 const wiggle=reduced?0:18*Math.sin(idle*1.35)+56*r.tail;
 ctx.save();ctx.translate(width/2,p.y+2.0);ctx.scale(scale*p.sx,scale*p.sy);ctx.translate(-W/2,-H);
 seatBody(ctx,img,wiggle);
 ctx.save();ctx.translate(0,r.nod*30);
 head(ctx,img,{idle,phase:0,q:1,bob:0},r);ctx.restore();
 if(r.light>.02){ctx.save();ctx.globalAlpha=r.light*.5;ctx.fillStyle=RED;ctx.beginPath();ctx.arc(566,880,43+12*r.light,0,Math.PI*2);ctx.fill();ctx.restore()}
 ctx.restore();
}
function mount(){
 const form=document.getElementById('composer'),stage=document.getElementById('shunt-stage'),canvas=document.getElementById('shunt-canvas');
 if(!form||!stage||!canvas)return null;
 const ctx=canvas.getContext('2d');if(!ctx)return null;
 const rm=matchMedia('(prefers-reduced-motion: reduce)');
 const image=new Image();
 let active=false,online=false,state='idle',stateSince=0,entered=0,raf=0,ready=false,failed=false,pausedAt=null;
 let width=0,height=0,size=0;
 const now=()=>performance.now();
 function measure(){
  const rect=stage.getBoundingClientRect();
  width=rect.width;height=rect.height;size=height/STAGE_RATIO;
  // CSS provides the exact baseline; read the custom size to avoid form-border drift.
  const value=parseFloat(getComputedStyle(stage).getPropertyValue('--shunt-size'));
  if(Number.isFinite(value)&&value>0)size=value;
  const d=Math.min(window.devicePixelRatio||1,3);
  const w=Math.round(width*d),h=Math.round(height*d);
  if(w>0&&h>0&&(canvas.width!==w||canvas.height!==h)){canvas.width=w;canvas.height=h}
  ctx.setTransform(d,0,0,d,0,0);
 }
 function setState(next){
  if(!active||!STATES[next]||next===state)return;
  state=next;stateSince=now();stage.dataset.state=next;stage.title=STATES[next];schedule();
 }
 function tick(ts){
  raf=0;if(!active||!ready||document.hidden||failed)return;
  if(durations[state]&&(ts-stateSince)/1000>durations[state])setState(online?'idle':'offline');
  if(width>0&&height>0&&size>0){
   try{draw(ctx,image,{width,height,size,age:(ts-entered)/1000,state,stateAge:(ts-stateSince)/1000,reduced:rm.matches})}
   catch(e){failed=true;stage.hidden=true;form.classList.remove('has-shunt');return}
  }
  if(!rm.matches||durations[state])schedule();
 }
 function schedule(){if(!raf&&active&&ready&&!failed&&!document.hidden)raf=requestAnimationFrame(tick)}
 function resize(){if(!active||!ready)return;measure();schedule()}
 function sync({active:next,online:available,busy}){
  online=!!available;next=!!next;
  if(next!==active){active=next;if(!active){if(raf)cancelAnimationFrame(raf);raf=0;stage.hidden=true;form.classList.remove('has-shunt');return}
   entered=stateSince=now();state=busy?'thinking':online?'idle':'offline';stage.dataset.state=state;stage.title=STATES[state];
   if(ready&&!failed){stage.hidden=false;form.classList.add('has-shunt');resize()}
  }else if(active&&!busy&&(state==='idle'||state==='offline')&&state!==(online?'idle':'offline'))setState(online?'idle':'offline');
 }
 image.onload=()=>{ready=true;if(active){entered=now();stage.hidden=false;form.classList.add('has-shunt');resize()}};image.onerror=()=>{failed=true;stage.hidden=true;form.classList.remove('has-shunt')};image.src='/shunt-sit.webp';
 if(typeof ResizeObserver!=='undefined')new ResizeObserver(resize).observe(form);
 window.addEventListener('resize',resize);
 if(rm.addEventListener)rm.addEventListener('change',resize);
 document.addEventListener('visibilitychange',()=>{if(document.hidden){pausedAt=now();if(raf)cancelAnimationFrame(raf);raf=0}else{if(pausedAt!==null){const delta=now()-pausedAt;entered+=delta;pausedAt=null}resize()}});
 return {sync,setState,frame:f=>{const next=frameState(f);if(next)setState(next)}};
}
if(typeof module!=='undefined'&&module.exports)module.exports={isShunt,frameState,expression,jumpPose,draw,JUMP,SETTLE,STAGE_RATIO,STATES};
if(typeof document!=='undefined'){try{globalThis.EidrumShunt=mount()}catch(_){/* mascot is optional; never block the chat */}}
})();
