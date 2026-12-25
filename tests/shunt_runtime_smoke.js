const assert=require('node:assert/strict');
const {isShunt,frameState,expression,jumpPose,JUMP,SETTLE,STAGE_RATIO,STATES}=require('../eidrum/web/shunt.js');
assert.ok(isShunt({id:1,name:'Шунт'},1));
assert.ok(isShunt({persona_profile_id:1,persona_name:'Шунт'},1));
assert.equal(isShunt({id:2,name:'Другой'},1),false);
assert.equal(isShunt(null,1),false);
for(const [frame,state] of [[{type:'thinking',phase:'thinking'},'thinking'],[{type:'thinking',phase:'answer'},'answering'],[{type:'delta'},'answering'],[{type:'review'},'reviewing'],[{type:'tool'},'working'],[{type:'done'},'done'],[{type:'error'},'error']])assert.equal(frameState(frame),state);
for(const size of [48,64,78]){
 const baseline=size*STAGE_RATIO;
 assert.ok(jumpPose(0,baseline,size).y>baseline+size);
 const peak=jumpPose(JUMP*.69,baseline,size);assert.ok(peak.y<baseline-size*.15);
 assert.equal(jumpPose(JUMP,baseline,size).y,baseline);
 assert.ok(jumpPose(JUMP+SETTLE/2,baseline,size).sy<1);
 assert.equal(jumpPose(JUMP+SETTLE,baseline,size).y,baseline);
 assert.equal(jumpPose(0,baseline,size,true).y,baseline);
 assert.equal(jumpPose(JUMP+SETTLE,baseline,size).sx,1);
}
for(const state of Object.keys(STATES))for(let i=0;i<180;i++){
 const r=expression(state,i/60);assert.ok(Object.values(r).every(Number.isFinite));
 const staticPose=expression(state,i/60,true);assert.equal(staticPose.tail,0);assert.equal(staticPose.tilt,0);
}
assert.notDeepEqual(expression('thinking',.5),expression('reviewing',.5));
assert.notDeepEqual(expression('done',.3),expression('error',.3));
console.log('PASS Shunt NPC identity, stream phases, centered jump and landing, motion reduction and expressions');
