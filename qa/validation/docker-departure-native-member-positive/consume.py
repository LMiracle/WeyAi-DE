"""Execute the exact host member reader once. Output only safe metadata and digests."""
import json,os,sys,hashlib
from pathlib import Path
sys.path.insert(0,'/input');import docker_history_member as m
from docker_departure_history_projection import checked_history_rows
try:
    f=json.load(sys.stdin);sc=f['scope'];assert os.getuid()==11001
    wire=m.UnixMemberGET(path=Path('/bridge/member/member.sock'),dir_pin=tuple(map(int,f['dir_pin'])),socket_pin=tuple(map(int,f['socket_pin'])),peer_uid=11001,workspace=sc['workspace'],room=sc['room'],member_session=lambda:f['token'])
    seen=[]
    def get(room,ws,route,cursor,deadline):
        v=wire(room,ws,route,cursor,deadline);seen.append([route,cursor,len(v) if route=='history' else None]);return v
    tags={k:f[k] for k in ('lease_id','native_fence_sha256')};r=m.MemberHistoryReader(sc,get).for_lease(**tags)('member',sc|tags);rows=r['rows'];result=checked_history_rows(rows)
    assert seen==[['principal',None,None],['history',None,100],['history',2,1],['principal',None,None]] and len(rows)==101 and rows[100][-1][:4]==rows[0][:4] and rows[100][1]==101
    print(json.dumps(dict(result=result,seen=seen,first=rows[0][0],last=rows[100][0],full_hash=rows[0][4],preview_hash=rows[100][-1][4],request_id=sc['request_id'],room=sc['room'])))
except Exception as e:
    print(json.dumps({'error':e.code if isinstance(e,m.Problem) else type(e).__name__}));raise SystemExit(1)
