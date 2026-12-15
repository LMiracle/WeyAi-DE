"""Loopback-only lab adapters: one fixed IM socket plus a keyless fixture model."""
import asyncio
import json
import re
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LO = '127.0.0.1'
IM_PORT, MODEL_PORT = 18443, 18444
IM_SOCKET = '/run/imwire/im.sock'
LIMIT = 131072  # Match the upstream limit in the frozen employee engine.
SUM = re.compile(r'请汇总两笔合成金额：\s*([0-9]{1,12})\s*元\s*和\s*([0-9]{1,12})\s*元\s*，\s*只返回合计。')


def model_reply(body):
    if (not isinstance(body, dict) or body.get('model') != 'deployment-chat' or body.get('stream') is not True
            or body.get('tools') or body.get('functions') or body.get('tool_choice') not in (None, 'none')
            or body.get('function_call') not in (None, 'none')):
        raise ValueError('MODEL_REQUEST')
    messages = body.get('messages')
    if not isinstance(messages, list) or not 1 <= len(messages) <= 4:
        raise ValueError('MODEL_MESSAGES')
    matches = []
    for msg in messages:
        if not isinstance(msg, dict) or msg.get('role') not in ('system', 'developer', 'user') or msg.get('tool_calls'):
            raise ValueError('MODEL_MESSAGES')
        text = msg.get('content')
        if isinstance(text, list) and all(isinstance(p, dict) and p.get('type') == 'text' and isinstance(p.get('text'), str) for p in text):
            text = ''.join(p['text'] for p in text)
        if not isinstance(text, str):
            raise ValueError('MODEL_CONTENT')
        if msg['role'] == 'user' and (match := SUM.fullmatch(text)):
            matches.append(match)
    if len(matches) != 1:
        raise ValueError('MODEL_FIXTURE')
    first, second = matches[0].groups()
    return f'合计{int(first) + int(second)}元。'


class Model(BaseHTTPRequestHandler):
    timeout = 4
    counts = {'requests': 0, 'accepted': 0, 'rejected': 0}
    lock = threading.Lock()

    def log_message(self, *_):
        pass

    def send_body(self, status, kind, data):
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == '/healthz':
            self.send_body(200, 'application/json', b'{"ok":true}')
        elif self.path == '/audit':
            with self.lock:
                data = json.dumps(self.counts, sort_keys=True).encode()
            self.send_body(200, 'application/json', data)
        else:
            self.send_body(404, 'application/json', b'{}')

    def do_POST(self):
        if self.path != '/v1/chat/completions':
            self.send_body(404, 'application/json', b'{}')
            return
        try:
            length = self.headers.get_all('Content-Length') or []
            if (len(length) != 1 or not re.fullmatch(r'[0-9]{1,6}', length[0])
                    or not 0 < int(length[0]) <= LIMIT or 'Transfer-Encoding' in self.headers
                    or 'Authorization' in self.headers or 'X-API-Key' in self.headers):
                raise ValueError('MODEL_FRAME')
            size = int(length[0])
            body = self.rfile.read(size)
            if len(body) != size:
                raise ValueError('MODEL_FRAME')
            result = model_reply(json.loads(body))
        except (OSError, ValueError, RecursionError):
            with self.lock:
                self.counts['requests'] += 1
                self.counts['rejected'] += 1
            self.send_body(400, 'application/json', b'{"error":"MODEL_FIXTURE"}')
            return
        with self.lock:
            self.counts['requests'] += 1
            self.counts['accepted'] += 1
        chunks = [dict(id='fixture', object='chat.completion.chunk', created=1, model='deployment-chat',
                       choices=[dict(index=0, delta=delta, finish_reason=stop)])
                  for delta, stop in [({'role': 'assistant', 'content': result}, None), ({}, 'stop')]]
        data = (''.join('data: ' + json.dumps(chunk) + '\n\n' for chunk in chunks) + 'data: [DONE]\n\n').encode()
        self.send_body(200, 'text/event-stream', data)


class ModelServer(ThreadingHTTPServer):
    def handle_error(self, *_):
        pass


async def pump(reader, writer, timeout=None):
    while data := await asyncio.wait_for(reader.read(65536), timeout):
        writer.write(data)
        await asyncio.wait_for(writer.drain(), 15)
    writer.write_eof()


async def bridge(reader, writer, slots):
    if slots.locked():
        writer.close()
        return
    async with slots:
        peer = None
        tasks = []
        try:
            source, peer = await asyncio.wait_for(asyncio.open_unix_connection(IM_SOCKET), 3)
            # After the SSE request the client can remain silent indefinitely while pings flow back.
            tasks = [asyncio.create_task(pump(reader, peer)), asyncio.create_task(pump(source, writer, 90))]
            await asyncio.gather(*tasks)
        except OSError:
            pass  # No request, credential, or upstream error body is logged.
        finally:
            for task in tasks:
                task.cancel()
            for stream in (writer, peer):
                if stream is not None:
                    stream.close()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)


async def serve():
    if {name for _, name in socket.if_nameindex()} != {'lo'}:
        raise ValueError('SIDECAR_NAMESPACE')
    asyncio.get_running_loop().set_exception_handler(lambda *_: None)
    slots = asyncio.Semaphore(32)
    with ModelServer((LO, MODEL_PORT), Model) as model:
        async with await asyncio.start_server(lambda r, w: bridge(r, w, slots), LO, IM_PORT) as relay:
            threading.Thread(target=model.serve_forever, daemon=True).start()
            print('{"event":"sidecar_listening"}', flush=True)
            await relay.serve_forever()


if __name__ == '__main__':
    try:
        asyncio.run(serve())
    except (OSError, ValueError):
        print('{"event":"sidecar_stopped"}', flush=True)
        raise SystemExit(2) from None
