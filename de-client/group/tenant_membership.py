"""One-shot DE-Client probe. No group execution, wake stream, model, or arbitrary CLI."""
import json,os,re,socket,sys
from pathlib import Path


def need(condition,code):
    if not condition:raise ValueError(code)


def ident(s):return type(s) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}',s) is not None


def observe(b,installed,connect):
    # Trusted supervisor frame over stdin. Never accept routing/auth from an IM message or page.
    need(type(b) is dict and set(b)=={'target','revision','digest','public','group','computer','im_base','device_token'},'FRAME')
    t=b['target'];need(type(t) is dict and set(t)=={'tenant','workspace','employee','host','instance'} and all(ident(x) for x in t.values()),'TARGET')
    need(type(b['revision']) is int and 0<b['revision']<2**53 and all(type(b[k]) is str and re.fullmatch('[a-f0-9]{64}',b[k]) for k in ('digest','public')),'PIN')
    room=b['group'];computer=b['computer'];token=b['device_token'];need(ident(room) and ident(computer) and type(token) is str and re.fullmatch('[!-~]{1,2048}',token),'BOOT')
    def check_install():
        groups=installed(b)['groups'];need(type(groups) is list and len(groups)<=32 and all(ident(x) for x in groups) and len(set(groups))==len(groups) and room in groups,'GROUP_NOT_INSTALLED')
    check_install();api=connect(b['im_base'],t['workspace']);emp=t['employee']
    assigned=api.open('/api/computers/me/agents',token)
    need(type(assigned) is list and len(assigned)==1 and type(assigned[0]) is dict and assigned[0].get('id')==emp,'ASSIGNMENT')
    auth=api.open('/api/agents/'+emp+'/runtime-token',token,{})
    jwt=auth.get('token') if type(auth) is dict else None
    need(type(jwt) is str and re.fullmatch('[!-~]{1,8192}',jwt) and jwt!=token,'IDENTITY')
    v=api.open('/runtime/de-group-membership/'+room,jwt)
    expected=dict(workspace=t['workspace'],employee=emp,computer=computer,group=room)
    need(type(v) is dict and set(v)==set(expected)|{'member','assignment'} and v['member'] is True and ident(v['assignment']) and all(v[k]==x for k,x in expected.items()),'MEMBERSHIP_UNCONFIRMED')
    check_install()
    return dict(format='de-member-observation/1',target=dict(t),revision=b['revision'],digest=b['digest'],computer=computer,group=room,assignment=v['assignment'],membership='confirmed')


def main():
    # Operator projects these pinned service modules and the original seat read-only, as for tenant_worker.
    need(sys.platform=='linux' and os.geteuid()!=0 and not Path('/mnt').exists() and {n for _,n in socket.if_nameindex()}=={'lo'},'PRIVATE_SEAT_REQUIRED')
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from tenant_worker import active_profile
    from employee import Loopback
    raw=sys.stdin.buffer.read(8193);need(0<len(raw)<=8192,'FRAME');b=json.loads(raw);del raw
    return observe(b,active_profile,Loopback)

if __name__=='__main__':
    try:print(json.dumps(main(),ensure_ascii=True))
    except Exception:
        # An absent member, changed device, invalid receipt and unreachable observer do not grant rights.
        print('{"error":"MEMBERSHIP_UNCONFIRMED"}');sys.exit(2)
