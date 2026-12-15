// Disposable smoke helper: open the real owner DM without sending an initial message.
const { request } = require('http');
const { readFileSync } = require('fs');
try {
  const token = JSON.parse(readFileSync('/state/app/sessions.json'))['A-backup'];
  const body = JSON.stringify({otherId:'A-sales'});
  const req = request({ socketPath:'/imwire/im.sock', path:'/api/conversations/direct', method:'POST',
    headers: { 'X-Company-Id':'A', 'Authorization':'Bearer '+token, 'Content-Type':'application/json', 'Content-Length':Buffer.byteLength(body) },
    signal: AbortSignal.timeout(5000) }, res => {
      let result = '';
      res.on('data', data => result += data);
      res.on('end', () => {
        try {
          const d = JSON.parse(result);
          if (![200,201].includes(res.statusCode) || !d.id) throw Error();
          process.stdout.write(JSON.stringify({room:d.id}));
        } catch { process.exitCode = 2; }
      });
    });
  req.on('error', () => process.exitCode = 2);
  req.end(body);
} catch { process.exitCode = 2; }
