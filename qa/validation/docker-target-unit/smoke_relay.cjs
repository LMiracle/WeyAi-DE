// Disposable smoke donor: the real native IM Unix endpoint + keyless SSE model.
const { createServer, connect } = require('net');
const http = require('http');
createServer(socket => {
  const upstream = connect('/imwire/im.sock');
  socket.on('error', () => upstream.destroy());
  upstream.on('error', () => socket.destroy());
  socket.pipe(upstream).pipe(socket);
}).listen(18443, '127.0.0.1');
http.createServer((req, res) => {
  if (req.url === '/health' && req.method === 'GET') { res.end('ok'); return; }
  let body = '';
  req.setEncoding('utf8');
  req.on('data', data => { body += data; if (body.length > 65536) req.destroy(); });
  req.on('end', () => {
    try {
      const q = JSON.parse(body);
      const sys = q.messages[0];
      if (req.method !== 'POST' || req.url !== '/v1/chat/completions' || req.headers.authorization ||
          q.tools || q.functions || q.model !== 'deployment-chat' || !q.stream || q.store ||
          sys.role !== 'system' || !sys.content.includes('Synthetic clerk') || !sys.content.includes('Answer plainly.') ||
          body.includes('SMOKE_PRIVATE_SEED') || q.messages.length !== 2 || q.messages[1].role !== 'user' ||
          !['First Docker transport check.', 'Second Docker transport check.'].includes(q.messages[1].content))
        throw Error();
      const chunks = [{role:'assistant', content:'Acknowledged by the isolated employee.'}, {}];
      res.writeHead(200, { 'Content-Type': 'text/event-stream' });
      chunks.forEach((delta, i) => res.write('data: ' + JSON.stringify({ id:'synthetic', object:'chat.completion.chunk', created:1, model:'deployment-chat', choices:[{index:0, delta, finish_reason:i ? 'stop' : null}] }) + '\n\n'));
      res.end('data: [DONE]\n\n');
    } catch { res.writeHead(400).end(); }
  });
}).listen(18444, '127.0.0.1');
