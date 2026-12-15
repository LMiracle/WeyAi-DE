// Only the DSH provider adapter sets this local session header. Never forward headers upstream.
import {createServer} from 'node:http';
import {once} from 'node:events';
import {readFile} from 'node:fs/promises';
import {setTimeout as delay} from 'node:timers/promises';
export const name='de-weekly-local-transport';
export const inject=['piAiProviders'];
const valid=s=>typeof s==='string' && /^de-[0-9a-f]{24}$/.test(s);
export async function apply(ctx){
  let bound=null, ordinal=0, pending=false;
  const server=createServer(async(req,res)=>{
    const sid=req.headers['x-qa-session'];
    if(!valid(sid)||(bound!==null&&bound!==sid)||pending||ordinal>=3||req.method!=='POST'||req.url!=='/v1/chat/completions'){
      res.writeHead(403).end();return;
    }
    pending=true; bound=sid; const n=++ordinal;
    try {
      let size=0;const chunks=[];
      for await(const b of req){size+=b.length;if(size>65536)throw Error();chunks.push(b);}
      process.stderr.write('WEEKLY_WIRE '+sid+' '+n+' '+Buffer.concat(chunks).toString('base64')+'\n');
      const end=Date.now()+90000;
      while(Date.now()<end){
        try {const data=await readFile('/de-return/'+n+'.sse');if(!data.length)throw Error();res.writeHead(200,{'Content-Type':'text/event-stream'}).end(data);return;}
        catch(e){if(e.code!=='ENOENT')throw e;await delay(45);}
      }
      res.writeHead(504).end();
    } catch {res.writeHead(502).end();} finally {pending=false;}
  });
  server.listen(0,'127.0.0.1');await once(server,'listening');ctx.effect(()=>()=>server.close());
  ctx.piAiProviders.register('weyai',{displayName:'Weekly sales QA',api:'openai-completions',baseURL:'http://127.0.0.1:'+server.address().port+'/v1',models:[{id:'deployment-chat',input:['text'],contextWindow:65536,maxTokens:1024}]});
  ctx.on('llm-pi-ai/request-headers',(r,headers,next)=>{
    if(r.provider==='weyai'){if(!valid(r.sessionId))throw Error('session');headers.set('x-qa-session',r.sessionId);headers.set('authorization','Bearer local-transport-only');}return next();
  });
}
