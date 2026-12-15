// QA-only transport: connects a network-isolated DSH to the host's one-request broker.
// No upstream credential, URL or account is available inside the employee container.
import {createServer} from 'node:http';
import {readFile} from 'node:fs/promises';
import {once} from 'node:events';
import {setTimeout as delay} from 'node:timers/promises';
export const name='de-qa-local-model'; export const inject=['piAiProviders'];
export async function apply(ctx) {
 const slots=new Set();
 const server=createServer(async(req,res)=>{try{
  const sid=req.headers['x-qa-session'];if(typeof sid!=='string'||!/^de-[0-9a-f]{24}$/.test(sid)||slots.has(sid)||slots.size>=2||req.method!=='POST'||req.url!=='/v1/chat/completions'){res.writeHead(403).end();return;}slots.add(sid);
  const chunks=[];let n=0;for await(const b of req){n+=b.length;if(n>65536)throw Error('body-limit');chunks.push(b)}
  process.stderr.write('DE_QA_REQUEST '+sid+' '+Buffer.concat(chunks).toString('base64')+'\n');
  const deadline=Date.now()+85000;let body;
  while(Date.now()<deadline){try{body=await readFile('/de-return/'+sid+'.sse');break}catch(e){if(e.code!=='ENOENT')throw e;await delay(80)}}
  if(!body)throw Error('no-reply');res.writeHead(200,{'Content-Type':'text/event-stream','Cache-Control':'no-store'}).end(body);
 }catch{res.writeHead(502).end()}});
 server.listen(0,'127.0.0.1');await once(server,'listening');ctx.effect(()=>()=>server.close());
 ctx.piAiProviders.register('weyai',{displayName:'DE-Server test configuration',api:'openai-completions',baseURL:'http://127.0.0.1:'+server.address().port+'/v1',models:[{id:'deployment-chat',input:['text'],contextWindow:65536,maxTokens:256}]});
 ctx.on('llm-pi-ai/request-headers',(request,headers,next)=>{if(request.provider==='weyai'){if(!/^de-[0-9a-f]{24}$/.test(request.sessionId??''))throw Error('missing DSH session');headers.set('x-qa-session',request.sessionId);headers.set('authorization','Bearer local-transport-only')}return next()});
}
