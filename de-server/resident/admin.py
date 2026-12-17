"""DE-Server HTTP front end. Private control pipe only; no IM or inference traffic."""
import json
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MAX = 2 * 1024 * 1024
ACTIONS = ('/save','/onboard','/pause','/resume','/restart','/retire','/chat')


def unique(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError('DUPLICATE_FIELD')
    return result


def serve():
    team=sys.argv[1:]==['--team']
    member=sys.argv[1:]==['--member']
    grant = secrets.token_urlsafe(32)
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def reply(self, code, obj):
            html = isinstance(obj, bytes)
            body = obj if html else json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Referrer-Policy','no-referrer')
            self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; img-src data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            self.send_header('Content-Type',('text/html' if html else 'application/json')+'; charset=utf-8')
            self.send_header('Content-Length',str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def setup(self):
            super().setup()
            self.connection.settimeout(8)

        def handle_api(self):
            post = self.command == 'POST'
            h = self.headers
            if (h.get_all('Host') != [host] or h.get_all('Origin',[]) not in ([origin], [])
                    or (post and h.get_all('Origin') != [origin])):
                return self.reply(403, {'error':'ORIGIN'})
            if not post and self.path == '/':
                return self.reply(200,Path(__file__).with_name('member.html' if member else 'team.html' if team else 'console.html').read_bytes())
            auth = h.get_all('Authorization',[])
            if len(auth)!=1 or not secrets.compare_digest(auth[0].encode(), ('Bearer '+grant).encode()):
                return self.reply(403, {'error':'AUTH'})
            allowed=(ACTIONS+('/send','/add','/renew') if team else ACTIONS) if post else (('/state','/history') if team else ('/state',))
            if member:allowed=('/send','/history','/download') if post else ('/roster',)
            if self.path not in allowed:
                return self.reply(404, {'error':'ROUTE'})
            obj = {}
            if post:
                try:
                    size = int(h.get('Content-Length','0'))
                    if (not 0<size<=(2*MAX if member else MAX) or h.get_all('Content-Length')!=[str(size)] or 'Transfer-Encoding' in h
                            or h.get_content_type()!='application/json'):
                        raise ValueError('SIZE')
                    obj = json.loads(self.rfile.read(size).decode(),object_pairs_hook=unique)
                    if not isinstance(obj,dict):
                        raise ValueError('BODY')
                except (ValueError, RecursionError, TimeoutError):
                    return self.reply(400, {'error':'INVALID_BODY'})
            with lock:
                print(json.dumps([self.path[1:],obj]),flush=True)
                line=sys.stdin.buffer.readline(8*MAX)
                if not line.endswith(b'\n'):
                    return self.reply(503, {'error':'CONTROL_UNAVAILABLE'})
                result=json.loads(line)
            self.reply(409 if result.get('error') else 200,result)

        do_GET = do_POST = handle_api

    with ThreadingHTTPServer(('127.0.0.1',0), Handler) as server:
        host = '127.0.0.1:'+str(server.server_port)
        origin = 'http://'+host
        print(json.dumps(dict(port=server.server_port, grant=grant)),flush=True)
        server.serve_forever()


if __name__ == '__main__':
    serve()
