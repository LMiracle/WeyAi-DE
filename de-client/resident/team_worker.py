import sys,json,socket
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from group_process import serve

def configure(host):
    def infer(mid,rows):
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(185);s.connect('/run/model.sock')
            s.sendall(json.dumps(dict(employee=Path.cwd().name,origin=mid,rows=rows)).encode()+b'\n')
            with s.makefile('rb') as f:answer=json.loads(f.readline(65536))['answer']
            if not answer:raise ValueError('LOCAL_MODEL_ERROR')
            return answer
    host.bridge._infer=infer
    from direct_peer import rpc
    def web(tool,arg):
        result=rpc(web=[tool,arg])
        if not result:raise ValueError('WEB_UNAVAILABLE')
        return result
    host.web=web
if __name__=='__main__':serve(configure)
