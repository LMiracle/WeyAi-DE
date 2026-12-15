"""D4-only composition on the existing private IM source. No shared schema or service changes."""
from contextlib import contextmanager
from pathlib import Path
from team_bundle import TITLE,HOSTS


@contextmanager
def company(rt):
    g=rt.g_im
    original,klass=g._prepare,g._Company
    class Company(klass):
        def _api(self,actor,path,**kw):
            if path=='/api/conversations' and kw.get('method')=='POST':
                kw['body']=dict(kw['body'],title=TITLE)
            return super()._api(actor,path,**kw)

    def setup(helper,folder):
        original(helper,folder)
        sh=folder/'resident.sh';source=sh.read_text();anchor='stage=postgres\n'
        rt.need(source.count(anchor)==1 and set(g.AGENTS)==set(HOSTS),'D4_TEMPLATE')
        operations=[]
        for name in ('group-membership-read','group-events-read','group-candidate-basis',
                     'dual-version-reply','group-write-scope','team-contribution'):
            patch=f'"$project/de-im/patches/employee-{name}.patch"'
            operations.append(f'(cd "$M/test"; git apply --check {patch}; git apply {patch})')
        for name in ('group-roster-clock','group-reply-roster-guard','team-contribution'):
            operations.append(f'cat "$project/de-im/migrations/{name}.sql" >> "$M/test/group-clock.sql"')
        sh.write_text(source.replace(anchor,'\n'.join(operations)+'\n'+anchor))
        host=folder/'host.fixture';source=host.read_text()
        anchor="app.use('/api',api); app.use('/runtime',runtimeRouter)"
        rt.need(source.count(anchor)==1,'IM_TEMPLATE')
        host.write_text(source.replace('import {readFileSync,writeSync}', 'import {appendFileSync,readFileSync,writeSync}').replace(anchor,r"""
        app.use((req,res,next)=>{
          if(req.method==='POST' && req.path==='/api/computers/heartbeat'){
            res.once('finish',()=>{if(res.statusCode===200) appendFileSync('../home/tenant-heartbeats','ok\n',{mode:0o600})})
          }
          next()
        }); """+anchor))
    g._prepare,g._Company=setup,Company
    try:
        with g.company() as im:
            rt.need(im._query("SELECT to_json(to_regclass('de_team_first') IS NOT NULL)"),'D4_SCHEMA')
            _,dm=im._api('A-backup','/api/conversations/direct',method='POST',body={'otherId':'A-finance'},expected=201)
            im.rooms={'A-sales':im.dm,'A-finance':im._id(dm['id'])}
            im._verify_room(im.rooms['A-finance'],'direct',('A-backup','A-finance'))
            im.devices={e:rt.w.enrolled(im,dict(tenant='A',employee=e,host=h)) for e,h in HOSTS.items()}
            rt.need(len({dev for dev,_ in im.devices.values()})==2 and len({*im.rooms.values(),im.group})==3,'DEVICE_COLLISION')
            yield im
    finally:g._prepare,g._Company=original,klass


def devices(im):
    return im._query("""SELECT json_object_agg(p.id,json_build_object('computer',c.id,
        'assignment',p.runtime_assignment_id,'last_seen',extract(epoch from c.last_seen_at),'version',c.daemon_version))
        FROM participants p JOIN computers c ON c.id=p.computer_id AND c.company_id=p.company_id
        WHERE c.company_id='A' AND p.kind='agent' AND p.departed_at IS NULL AND c.revoked_at IS NULL""")
