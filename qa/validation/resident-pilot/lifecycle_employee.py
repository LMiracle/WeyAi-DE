import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'de-client/resident'))
from group_process import serve

def configure(host):
    host.bridge._infer=lambda mid,rows:host.profile['name']+'：'+rows[-1]['content']+'已确认。'

if __name__=='__main__':serve(configure)
