import assert from 'node:assert/strict';import {createHash} from 'node:crypto';import * as mod from '../../../de-client/conversation/dsh-image-read.mjs';
const H=b=>createHash('sha256').update(b).digest('hex'),bytes=Buffer.from('normalized-test-only'),scope={tenant:'T',workspace:'A',employee:'E',instance:'I',room:'R'},ref={attachmentId:'sha256:'+H(bytes),bytes:bytes.length,mediaType:'image/jpeg',width:16,height:8,originalDimensions:{width:32,height:16},name:'fixture.png'},sid='de-'+'a'.repeat(24);
const raw=(r=ref)=>Buffer.from([{type:'session',version:4,id:sid,cwd:'/work',isSeeded:false,delegationDepth:0},{type:'user/message',data:{role:'user',id:'m1',source:{kind:'user'},content:[{type:'image',attachment:r}]}},{type:'turn/end',data:{reason:{kind:'completed'}}}].map(x=>JSON.stringify(x)).join('\n')+'\n');
const g={format:'de-normalized-image-read/1',scope,grant_id:'grant',session:sid,message:'m1',expires:180,issued:100,active:true,source_sha256:H('original'),log_sha256:H(raw()),image:ref};let grants=0,reads=0;const ctx={scope,clock:()=>120,grant:()=>{grants++;return structuredClone(g)},log:()=>raw(),image:async()=>{reads++;return {ref,data:bytes}}};const run=()=>mod.readNormalizedImage(ctx);const deny=async()=>await assert.rejects(run,{message:'IMAGE_UNAVAILABLE'});
switch(process.argv[2]){
case 'allowed_normalized_only':assert.deepEqual(await run(),bytes);assert.equal(reads,1);assert.equal(grants,2);break;
case 'wrong_human_scope':ctx.scope={...scope,room:'another'};await deny();assert.equal(reads,0);break;
case 'wrong_purpose':g.format='de-dsh-file-read/1';await deny();assert.equal(reads,0);break;
case 'source_instead_of_normalized':ctx.image=()=>({ref,data:Buffer.from('original')});await deny();break;
case 'changed_log_message':g.message='other';await deny();assert.equal(reads,0);break;
case 'wrong_dimensions':g.image={...ref,width:17};await deny();assert.equal(reads,0);break;
case 'expired':ctx.clock=()=>180;await deny();assert.equal(reads,0);break;
case 'late_revocation':ctx.grant=()=>++grants===1?g:{...g,active:false};await deny();assert.equal(reads,1);break;
case 'mismatched_service_ref':ctx.image=()=>({ref:{...ref,mediaType:'image/png'},data:bytes});await deny();break;
case 'reject_oversize':g.image={...ref,bytes:1048577};await deny();assert.equal(reads,0);break;
default:throw Error('case');}
