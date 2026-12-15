// Runs only as UID im via docker exec in this run's native IM container.
// Real member bearer and native WS ticket never leave this process.
const http = require('node:http');
const { readFileSync } = require('node:fs');
const { randomBytes, createHash } = require('node:crypto');
const token = JSON.parse(readFileSync('/state/app/sessions.json', 'utf8'))['A-backup'];
const socketPath = '/imwire/im.sock';
const check = (ok) => { if (!ok) throw Error('IM_BRIDGE'); };
const headers = { Host:'im.lab.invalid', Authorization:'Bearer '+token, 'X-Company-Id':'A' };
check(typeof token==='string' && token.length>=32 && process.getuid()===11001);
function request(method, path, body) {
  return new Promise((resolve, reject) => {
    const wire = body==null ? null : Buffer.from(JSON.stringify(body));
    const h = wire ? {...headers,'Content-Type':'application/json','Content-Length':wire.length} : headers;
    const req = http.request({socketPath, method, path, headers:h, signal:AbortSignal.timeout(5000), agent:false}, res=>{
      const chunks=[]; let bytes=0;
      res.on('error',reject);
      res.on('data',c=>{bytes+=c.length; if(bytes>512*1024)res.destroy(Error('IM_FRAME')); else chunks.push(c);});
      res.on('end',()=>{
        try {
          const raw=Buffer.concat(chunks).toString('utf8');
          check(!raw.includes(token));
          resolve({status:res.statusCode,body:res.statusCode<300?JSON.parse(raw):null});
        } catch(e) { reject(e); }
      });
    });
    req.on('error',reject); req.end(wire);
  });
}
async function main() {
  if(process.argv[1]==='ws') {
    const got=await request('POST','/api/auth/ws-ticket',null);
    const ticket=got.body?.ticket;
    check(got.status===200 && /^[A-Za-z0-9_-]{16,192}$/.test(ticket) && ticket!==token);
    const key=randomBytes(16).toString('base64');
    const accept=createHash('sha1').update(key+'258EAFA5-E914-47DA-95CA-C5AB0DC85B11','ascii').digest('base64');
    const req=http.request({socketPath,method:'GET',path:'/ws?t='+ticket,headers:{Host:'im.lab.invalid',
        Upgrade:'websocket',Connection:'Upgrade','Sec-WebSocket-Version':'13','Sec-WebSocket-Key':key},agent:false});
    const timer=setTimeout(()=>req.destroy(Error('IM_WS_TIMEOUT')),5000);
    req.on('error',()=>{process.exitCode=3;process.stdin.destroy();});
    req.on('response',res=>{clearTimeout(timer);res.resume();process.exitCode=3;process.stdin.destroy();});
    req.on('upgrade',(res, sock, head)=>{
      clearTimeout(timer);
      if(res.statusCode!==101 || res.headers['sec-websocket-accept']!==accept){sock.destroy();process.exitCode=3;return;}
      // Marker only; HTTP request headers and the ticket remain inside Docker.
      process.stdout.write(Buffer.from([1])); if(head.length)process.stdout.write(head);
      sock.on('error',()=>sock.destroy()); sock.on('close',()=>process.stdin.destroy());
      process.stdout.on('error',()=>sock.destroy());
      process.stdin.on('end',()=>sock.destroy());
      sock.pipe(process.stdout);process.stdin.pipe(sock);
    });
    req.end();return;
  }
  const chunks=[];let bytes=0;
  for await(const c of process.stdin){bytes+=c.length;check(bytes<=16384);chunks.push(c);}
  const {method,path,body}=JSON.parse(Buffer.concat(chunks));
  check((method==='GET'||method==='POST') && /^\/api\/[A-Za-z0-9_./?&=\-]{1,500}$/.test(path));
  const result=await request(method,path,body);
  process.stdout.write(JSON.stringify(result));
}
main().catch(()=>{process.exitCode=3;});
