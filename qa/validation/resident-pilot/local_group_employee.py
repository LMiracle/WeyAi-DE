import sys,json,socket
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'de-client/resident'))
from group_process import serve

def configure(host):
    def infer(mid,rows):
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(145);s.connect('/tmp/qa-ollama.sock')
            s.sendall(json.dumps(dict(employee=Path.cwd().name,origin=mid,rows=rows)).encode()+b'\n')
            with s.makefile('rb') as f:return json.loads(f.readline(65536))['answer']
    host.bridge._infer=infer
if __name__=='__main__':serve(configure)
