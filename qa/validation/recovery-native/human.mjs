// Cumora user drives a single DM and observes the two actual employee process exits.
import assert from 'node:assert/strict';
import {fork} from 'node:child_process';
import {once} from 'node:events';
import {writeSync} from 'node:fs';
import {createInterface} from 'node:readline';
import {client,cleanEnv} from './http.mjs';
const emit=(event,o={})=>writeSync(3,JSON.stringify({event,...o})+'\n');
const input=createInterface({input:process.stdin})[Symbol.asyncIterator]();
async function instruction(op){const v=await input.next();assert.ok(!v.done);const x=JSON.parse(v.value);assert.equal(x.op,op);return x}
let dev,stage='start';
function spawn(){dev=fork(new URL('./device.mjs',import.meta.url),[],{execArgv:[],env:{HOME:process.env.HOME,PATH:'/usr/bin:/bin',LANG:'C.UTF-8'},stdio:['ignore','ignore','ignore','ipc']});return once(dev,'exit')}
async function command(msg,op){stage=msg.op;const waiting=once(dev,'message',{signal:AbortSignal.timeout(45000)});dev.send(msg);const [r]=await waiting;if(r.op==='error')stage+=':device:'+r.line;assert.equal(r.op,op);const {op:_,...v}=r;return v}
process.once('message',async({url,nonce,sessions:[owner,user]})=>{try{
 cleanEnv();const api=client(url);const {code}=await api('/api/computers',owner,{},[201]);const bootstrap=await api('/api/computers/pair',null,{code,hostName:'a05-bootstrap',engines:['claude']});assert.deepEqual((await api('/api/computers/me/agents',bootstrap.deviceToken)).map(x=>x.id),['A-sales']);
 const firstExit=spawn();const pair=await command({op:'pair',url,code},'paired');await api('/api/agents/A-sales/computer',owner,{computerId:pair.computer,engine:'claude'});const ready=await command({op:'activate',url},'ready');emit('ready',ready);
 const dm=(await api('/api/conversations/direct',user,{otherId:'A-sales'},[200,201])).id;const path='/api/conversations/'+encodeURIComponent(dm)+'/messages';const id=(await api(path,user,{body:'汇总本周销售净额。',clientId:`a05-${nonce}-1`},[202])).id;
 const read=async()=>(await api(path,user)).map(r=>({dm:r.conversationId,id:r.id,author:r.authorId,body:r.body,quote:r.quotedMessageId??null}));
 const {source}=await command({op:'first'},'prompt');assert.deepEqual([source.room,source.id],[dm,id]);emit('prompt',{source});const {text}=await instruction('answer');assert.equal(typeof text,'string');
 const {effect}=await command({op:'answer',text},'committed');emit('before-exit',{effect,pid:ready.pid,userRows:await read()});await instruction('crash');dev.send({op:'crash'});const [exit,signal]=await firstExit;assert.equal(exit,23);emit('after-exit',{pid:ready.pid,exit,signal,userRows:await read()});
 await instruction('restart');const secondExit=spawn();const restarted=await command({op:'restart',url},'ready');emit('restarted',restarted);const {result}=await command({op:'recover'},'result');const [code2,signal2]=await secondExit;assert.equal(code2,0);emit('reconciled',{pid:restarted.pid,result,exit:code2,signal:signal2,userRows:await read()});process.exit(0)
}catch(e){dev?.kill();emit('failure',{stage,line:e.stack?.match(/human\.mjs:(\d+)/)?.[1]});process.exit(2)}});
