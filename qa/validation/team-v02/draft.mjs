// The interactive launcher's selected browser. Keep the bootstrap URL out of logs.
import {spawn} from 'node:child_process';
import {mkdtemp,rm} from 'node:fs/promises';
import {setTimeout as sleep} from 'node:timers/promises';
import path from 'node:path';
const url=Buffer.concat(await Array.fromAsync(process.stdin)).toString('utf8');
const origin=new URL(url).origin;
if(!/^http:\/\/127\.0\.0\.1:[0-9]+$/.test(origin))process.exit(2);
const dir=await mkdtemp(path.join(process.env.TEAM_CHECK_DIR,'headless-'));
const child=spawn('C:/Program Files/Google/Chrome/Application/chrome.exe',[
 '--headless=new','--remote-debugging-pipe','--no-first-run','--no-default-browser-check',
 '--disable-background-networking','--disable-component-update','--disable-sync','--disable-extensions',
 '--disable-breakpad','--disable-crash-reporter','--disable-gpu','--disable-quic',
 '--proxy-server=http://127.0.0.1:0','--proxy-bypass-list=<-loopback>;'+new URL(url).host,
 '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--user-data-dir='+dir,'about:blank'],
 {stdio:['ignore','ignore','ignore','pipe','pipe'],windowsHide:true});
const finished=new Promise(resolve=>{child.once('exit',resolve);child.once('error',resolve)});
let seq=0,buf='',sid;
const pending=new Map();
function ask(method,params={},sessionId=sid){
 return new Promise((resolve,reject)=>{
   const id=++seq,t=setTimeout(()=>{pending.delete(id);reject(Error('CDP_TIMEOUT'))},7000);
   pending.set(id,{resolve,reject,t});child.stdio[3].write(JSON.stringify({id,method,params,...(sessionId?{sessionId}:{})})+'\0');
 });
}
child.stdio[4].setEncoding('utf8').on('data',chunk=>{
 buf+=chunk;let i;
 while((i=buf.indexOf('\0'))>=0){const m=JSON.parse(buf.slice(0,i));buf=buf.slice(i+1);
   const p=pending.get(m.id);if(p){pending.delete(m.id);clearTimeout(p.t);if(m.error)p.reject(Error('CDP'));else p.resolve(m.result)}
 }
});
try{
 const {targetId}=await ask('Target.createTarget',{url:'about:blank'});
 sid=(await ask('Target.attachToTarget',{targetId,flatten:true})).sessionId;
 await ask('Page.navigate',{url});
 const end=Date.now()+16000;
 while(Date.now()<end){
  const {result}=await ask('Runtime.evaluate',{expression:`location.hash==='' && ['A-sales','A-finance'].every(k=>document.querySelector('#roster')?.textContent.includes(k+'（草稿）')) && document.body.innerText.includes('v0.2') && !!document.querySelector('#peerChat')?.hidden && !!document.querySelector('#imChat')?.hidden`,returnByValue:true});
  if(result.value===true){process.stdout.write('DRAFT_ONLY');break}
  await sleep(100);
 }
}finally{
 try{await ask('Browser.close',{},null)}catch{}
 await Promise.race([finished,sleep(3000)]);if(child.exitCode===null)child.kill();await finished;
 await rm(dir,{recursive:true,maxRetries:8,retryDelay:125});
}