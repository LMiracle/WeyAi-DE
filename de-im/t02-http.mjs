// Human/provisioning test client. Employee operations run in a separate device process;
// never receives a DB URL, server signer, OS/cloud credentials, expected.json or business CSV.
import assert from 'node:assert/strict';
let stage='ipc';const emit=(label,fields={})=>console.log('T02 '+JSON.stringify({label,...fields}));
process.once('message',async ({url,sessions:[owner,requester,manager]})=>{try{
 assert.match(url,/^http:\/\/127\.0\.0\.1:\d+$/);const A='A', agent='A-sales', marker='T02-SYNTH-PRIVATE-REQUEST';
 async function req(label,path,token,body,expected=[200]){stage=label;const h={'x-company-id':A};if(token)h.authorization='Bearer '+token;if(body!==undefined)h['content-type']='application/json';const method=body===undefined?'GET':'POST';const res=await fetch(url+path,{method,headers:h,body:body===undefined?undefined:JSON.stringify(body),signal:AbortSignal.timeout(15000)});emit(label,{method,path,status:res.status});assert.ok(expected.includes(res.status));return res.json()}
 for(const [id,token] of [['A-requester',requester],['A-manager',manager]]){const x=await req(id+'.me','/api/auth/me',token);assert.equal(x.user.id,id);assert.ok(x.companies.some(c=>c.id===A&&c.role==='member'));}
 const code=(await req('owner.issue','/api/computers',owner,{},[201])).code;assert.ok(code);
 const first=await req('device.initial.pair','/api/computers/pair',null,{code,hostName:'t02-fixture-initial',engines:['claude']});
 const {fork}=await import('node:child_process');const {once}=await import('node:events');const device=fork(new URL('./t02-device.mjs',import.meta.url),[],{execArgv:[],env:{PATH:'/usr/bin:/bin',HOME:process.env.HOME,LANG:'C.UTF-8'},stdio:['ignore','inherit','inherit','ipc']});
 async function command(op,expected,payload={}){stage='device.'+op;const p=once(device,'message',{signal:AbortSignal.timeout(28000)});device.send({op,...payload});const [answer]=await p;assert.equal(answer.op,expected);return answer}
 const target=await command('pair','paired',{url,code});assert.notEqual(first.computerId,target.id);await req('owner.assign','/api/agents/A-sales/computer',owner,{computerId:target.id,engine:'claude'});
 await command('activate','ready');assert.deepEqual((await req('initial.after','/api/computers/me/agents',first.deviceToken)).map(x=>x.id),[]);emit('roster.assertions',{tenant:A,target:[agent],previous:[]});
 const dm=(await req('requester.open.dm','/api/conversations/direct',requester,{otherId:agent},[200,201])).id;const msg=await req('requester.send','/api/conversations/'+dm+'/messages',requester,{body:marker,clientId:'t02-single-message'},[202]);
 const seen=await command('receive','observed');assert.ok(seen.matched&&seen.conversation===dm);
 const hist=await req('requester.history','/api/conversations/'+dm+'/messages',requester);assert.ok(hist.some(x=>x.id===msg.id&&x.body===marker));
 const denied=await req('manager.nonmember.history','/api/conversations/'+dm+'/messages',manager,undefined,[404]);assert.ok(!JSON.stringify(denied).includes(marker));
 emit('dm.assertions',{messageId:msg.id,conversationId:dm,employeeSawMarker:true,senderSawSameId:true,outsider:'A-manager',outsiderSawMarker:false});
 process.exit(0);
 }catch(e){emit('client.error',{stage,type:e.name});process.exit(2)}});
