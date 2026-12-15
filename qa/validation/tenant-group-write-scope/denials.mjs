import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {createHash} from 'node:crypto';
import {openExplicitReplyPeer} from '../../../de-client/group/observe-installed-events.mjs';
import {submitApprovedGroupReply} from '../../../de-client/group/explicit-group-reply.mjs';
const mode=process.argv[2], digest=x=>createHash('sha256').update(x).digest('hex');
const stamp='23000000-0000-4000-8000-000000000001', pin=digest('fixture-code'),text='确认。',employee='A-sales',room='A-room';
const binding={target:{tenant:'t',workspace:'A',employee,host:'local',instance:'one'},computer:'dev',assignment:'generation',digest:pin,public:pin,revision:1};
const approval={group:room,route_digest:pin,route_revision:1,expires:Math.floor(Date.now()/1000)+60};const scope={binding,approval};
const info={root:'root',sequence:1,clauses:[0],messageVersion:stamp,memberVersion:stamp,routeRevision:1,routeDigest:pin,envelope:pin};const grant={format:'de-explicit-group-reply/1',binding,group:room,...info,textSha256:digest(text),expires:approval.expires};
const hidden={error:'group not available',code:'DE_GROUP_NOT_AVAILABLE'};
const cases={hidden:[404,hidden,'rejected'],generic:[404,{error:'not found'},'delivery_unknown'],unavailable:[503,hidden,'delivery_unknown'],polluted:[404,{...hidden,extra:'fixture'},'delivery_unknown']};const [status,body,state]=cases[mode];let writes=0;
const server=createServer((req,res)=>{req.resume();res.setHeader('Content-Type','application/json');let result;if(req.url==='/api/computers/me/agents')result=[{id:employee}];else if(req.url==='/api/agents/A-sales/runtime-token')result={token:'only-test-runtime'};else if(req.url==='/runtime/de-group-reply'&&req.method==='POST'){writes++;res.statusCode=status;result=body}else throw Error('unexpected request');res.end(JSON.stringify(result))});
await new Promise(r=>server.listen(0,'127.0.0.1',r));try{const peer=await openExplicitReplyPeer({...scope,im_base:'http://127.0.0.1:'+server.address().port,device_token:'only-test-device'});const h={describe:()=>info,recheck:async()=>'unchanged_readonly'};const op=()=>submitApprovedGroupReply(h,scope,grant,text,{installed:()=>pin,send:peer.send});assert.deepEqual(await op(),state==='rejected'?{state,reason:'DE_GROUP_NOT_AVAILABLE'}:{state});assert.deepEqual(await op(),{state:'consumed'});assert.equal(writes,1);}finally{await new Promise(r=>server.close(r))}
