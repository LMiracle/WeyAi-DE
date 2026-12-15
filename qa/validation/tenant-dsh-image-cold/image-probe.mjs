// Isolated QA consumer for the built-in image service. Not registered as a tool.
import {readFileSync,writeFileSync,lstatSync,realpathSync} from 'node:fs';
import {readNormalizedImage} from './dsh-image-read.mjs';
export const name='qa-image-storage';export const inject=['attachments'];
const must=v=>{if(!v)throw Error('REFUSED')};
const json=p=>JSON.parse(readFileSync(p,'utf8'));
export async function apply(ctx){
 const mode=readFileSync('/qa-mode','utf8');let result;
 try{
   if(mode==='seed'){
     const refs=await ctx.attachments.saveImage({mediaType:'image/png',name:'fixture.png',data:readFileSync('/source.png')});
     result={ok:true,ref:refs,path:ctx.attachments.imageHostPath(refs)};
   }else{
     const p='/seat/grant.json',scope=json('/seat/scope.json');let attempted=0;
     try{const bytes=await readNormalizedImage({scope,clock:()=>Math.floor(Date.now()/1000),grant:()=>json(p),
       log:sid=>{const p=`/copy/dsh/sessions/--work--/${sid}/session.v4.jsonl`;must(realpathSync(p)===p && lstatSync(p).size<=1048576);return readFileSync(p)},
       image:async ref=>{attempted++;const sha=ref.attachmentId.slice(7),p=`/copy/dsh/attachments/v1/objects/${sha.slice(0,2)}/${sha}`;must(ctx.attachments.imageHostPath(ref)===p && realpathSync(p)===p && lstatSync(p).size===ref.bytes);return ctx.attachments.readImage(ref)}});
       result={ok:true,bytes:bytes.toString('base64'),attempted};
     }catch{result={ok:false,error:'IMAGE_UNAVAILABLE',attempted}}
   }
 }catch(e){let cur=e,chain=[];while(cur&&chain.length<4){const msg=String(cur.message||'');chain.push({code:typeof cur.code==='string'&&/^[A-Z_0-9]{2,80}$/.test(cur.code)?cur.code:null,name:String(cur.name||'').slice(0,40),sharp:/sharp/i.test(msg),moduleMissing:/cannot find module|cannot load|could not load|module not found/i.test(msg)});cur=cur.cause}result={ok:false,error:'SAVE_REFUSED',chain}}
 writeFileSync('/work/result.json',JSON.stringify(result),{flag:'wx',mode:0o600});
}
