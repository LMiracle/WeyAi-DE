"""Offline Cumora, real devices, synthetic employees. Model transport only is scripted."""
from contextlib import ExitStack
from pathlib import Path
import sys, os, json, tempfile, hashlib,time
ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT/p) for p in ('qa/validation/g01','qa/validation/a02-web','de-client/resident','de-server/resident')]
import g_im as g, worker as w
from turn_host import TurnHost
from directory_store import DEFAULT,revision_digest
from group_turn import GroupTurn
from group_peer import GroupPeer

names={'A-sales':'小陈','A-finance':'小林','A-sales2':'小王'}
g.AGENTS=tuple(names)
original=g._prepare

def setup(helper,folder):
    original(helper,folder)
    f=folder/'resident.sh';s=f.read_text();anchor='stage=postgres\n';assert s.count(anchor)==1
    parts=[]
    for name in ('group-membership-read','group-events-read','group-candidate-basis','dual-version-reply','group-write-scope','team-contribution','resident-siblings'):
        parts.append('(cd "$M/test"; git apply "$project/de-im/patches/employee-'+name+'.patch")')
    for name in ('group-roster-clock','group-reply-roster-guard','resident-contribution'):
        parts.append('cat "$project/de-im/migrations/'+name+'.sql" >> "$M/test/group-clock.sql"')
    f.write_text(s.replace(anchor,'\n'.join(parts)+'\n'+anchor))
g._prepare=setup

class Idle:
    def request(self,q,timeout):return {'work':None}

def run():
    with g.company() as im, ExitStack() as stack:
        tmp=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        devices={k:w.enrolled(im,dict(tenant='A',employee=k,host=k+'-linux')) for k in names}
        assert len(set(d for d,_ in devices.values()))==3
        room=im.group;peers={};calls=[]
        import subprocess
        h=im._helper
        subprocess.run([*h.AS_POSTGRES,f'{h.PG}/psql','-XAtqw','-h',str(im._directory/'s'),'-p','35432','-d','t03_test','-v','ON_ERROR_STOP=1','-v','room='+im._id(room)],
             input=b"INSERT INTO de_group_seats SELECT 'A', :'room',participant_id FROM conversation_members WHERE company_id='A' AND conversation_id=:'room' AND participant_id IN ('A-sales','A-finance','A-sales2');",env=h.CLEAN_ENV,check=True,timeout=10)
        assert im._query("SELECT to_json(count(*)) FROM de_group_seats")==3
        config=dict(orgId='A',groupId=room,contactId='A-finance',employees=[dict(id=k,aliases=[v,'财务' if k=='A-finance' else '销售']) for k,v in names.items()])
        raw=json.dumps(dict(format='de-group-routing/1',revision=1,tenant='org',mode='mentions_and_aliases',config=config),ensure_ascii=False).encode()
        for k,(device,key) in devices.items():
            token=w.api(im.port,'/api/agents/'+k+'/runtime-token',key,{})['token']
            assignment=im._query("SELECT to_json(runtime_assignment_id) FROM participants WHERE company_id='A' AND id='"+k+"'")
            folder=tmp/k/'employee';folder.mkdir(parents=True)
            profile=DEFAULT|dict(name=names[k],role=config['employees'][list(names).index(k)]['aliases'][1],limit=100)
            host=stack.enter_context(TurnHost(Idle(),folder,dict(profile=profile,digest=revision_digest(profile))))
            host.resume(time.time()+180)
            def infer(mid,rows,who=k):
                calls.append((who,mid,rows[-1]['content']))
                return names[who]+'：'+rows[-1]['content']+'已确认。'
            host.bridge._infer=infer
            scope=dict(employee=k,workspace='A',tenant='org',group=room,revision=1,digest=hashlib.sha256(raw).hexdigest())
            peers[k]=GroupPeer(GroupTurn(host,raw,scope,device,assignment),im.port,token)
        def history():
            rows=im.sql(room);assert rows==im.view('A-peer',room)==im.view('A-backup',room);return rows
        def start(text):
            offset=len(history());mid=im.post('A-backup',room,text)
            drafts={k:peer.read_draft(offset) for k,peer in peers.items()}
            return mid,{k:v for k,v in drafts.items() if v}
        def verify(text,authors):
            mid,drafts=start(text);assert set(drafts)==set(authors),list(drafts)
            for k in authors:assert peers[k].commit(drafts[k])=='posted',k
            assert [(m['author'],m['body']) for m in history() if m['quote']==mid]==[(k,drafts[k]['text']) for k in authors]
            print('verified',authors,flush=True)
        if '--local' in sys.argv:
            for key,peer in peers.items():
                def model(mid,rows,employee=key):
                    calls.append((employee,mid))
                    print(json.dumps(dict(employee=employee,rows=rows)),flush=True)
                    return json.loads(input())['answer']
                peer.turn.host.bridge._infer=model
            mid,drafts=start('；'.join('@'+k+' 介绍一下自己' for k in names))
            assert set(drafts)==set(names)
            for k,draft in drafts.items():
                assert names[k] in draft['text'] and not any(v in draft['text'] for other,v in names.items() if other!=k)
                assert peers[k].commit(draft)=='posted'
            rows=history()
            assert [(m['author'],m['body']) for m in rows if m['quote']==mid]==[(k,drafts[k]['text']) for k in names]
            assert calls==[(k,mid) for k in names]
            print(json.dumps(dict(verified={k:drafts[k]['text'] for k in names})),flush=True)
            return
        verify('小王，请说明交付时间',['A-sales2'])
        verify('@A-sales 确认报价；@A-finance 确认回款',['A-sales','A-finance'])
        assert [x[2] for x in calls]==['请说明交付时间','确认报价','确认回款']
        verify('销售，请确认本周计划',['A-finance']);verify('辛苦大家了',[]);assert len(calls)==3
        mid,drafts=start('@A-finance 请说明付款安排')
        im.post('A-backup',room,'更正，暂缓付款');before=history()
        assert peers['A-finance'].commit(drafts['A-finance'])=='stale'
        assert history()==before and not any(m['quote']==mid for m in before)
        print('correction rejected, SQL equals both histories',len(before),flush=True)
        offset=len(history())
        mid=im.post('A-backup',room,'@A-sales 说明库存；@A-sales2 说明客户反馈；@A-finance 说明预算')
        first=peers['A-sales'].read_draft(offset)
        second=peers['A-finance'].read_draft(offset)
        assert peers['A-sales'].commit(first)=='posted'
        late=peers['A-sales2'].read_draft(offset)
        assert late and peers['A-sales2'].commit(late)=='posted','late sibling'
        assert peers['A-finance'].commit(second)=='posted','third sibling'
        assert [m['author'] for m in history() if m['quote']==mid]==['A-sales','A-sales2','A-finance']
        print('three contributions including late pickup',flush=True)
        mid,drafts=start('@A-finance 说明审批进度')
        subprocess.run([*h.AS_POSTGRES,f'{h.PG}/psql','-XAtqw','-h',str(im._directory/'s'),'-p','35432','-d','t03_test','-v','ON_ERROR_STOP=1','-v','room='+im._id(room)],
             input=b"DELETE FROM conversation_members WHERE company_id='A' AND conversation_id=:'room' AND participant_id='A-sales2';",env=h.CLEAN_ENV,check=True,timeout=10)
        before=history();assert peers['A-finance'].commit(drafts['A-finance'])=='stale'
        assert history()==before
        del peers['A-sales2']
        verify('销售，请确认明日安排',['A-sales'])
        print('membership change rejected stale, remaining sales replied',flush=True)
if __name__=='__main__':run()
