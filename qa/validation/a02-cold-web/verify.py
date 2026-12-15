"""Read-only check: correlate the Windows receipt, both browser turns, both boots and the frozen artifacts."""
import hashlib
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def need(ok, message):
    if not ok:
        raise ValueError(message)


def file_sha(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def check(w):
    need(w['exit'] == 0 and w['cleanup_verified'] is True and w['sources_unchanged'] is True, 'run or teardown')
    r = w['result']; d = r['source_release']; pub = r['publish']; delivery = r['boot_delivery']; enrollment = r['enrollment']
    need(r['status'] == 'PASS_WSL_COLDBOOT_WEB_DM' and pub['release'] == pub['installed_digest'] == pub['approval_digest'] == delivery['base_release'] == d, 'release chain')
    need(r['device_pairs'] == r['apply_count'] == pub['apply_count'] == 1 and r['guest_state_preserved'], 'reinstallation or reenrollment')
    need(set(delivery['enabled'].values()) == {'enabled'} and len(delivery['enabled']) == 2 and len(delivery['files']) == 5, 'activation')
    need(pub['denied'] == {'wrong_binding':'BINDING','tampered_signature':'SIGNATURE'} and pub['checks']['negative_targets_empty'], 'negative controls')
    need(r['provider'] == 'scripted-loopback' and r['external_model_requests'] == 0, 'model scope')
    for rel in w['sources']:
        path = ROOT/rel
        need(path.parent.resolve() in (HERE,HERE.parent/'a02-web',HERE.parent/'seat-coldboot') and path.suffix in ('.py','.sh','.ts') and file_sha(path)==w['sources'][rel], 'driver source pin')
    for path in ('qa/evidence/verify13-hostpkg-4283cfdc96fe931a/weyai-de-worker-host_0.1.0~pilot1-1_amd64.deb','de-client/dist/pilot1/weyai-de-im-link_0.1.0~pilot1-1_amd64.deb'):
        need(file_sha(ROOT/path)==r['deb_sha256'][path], 'host package pin')
    need(file_sha(ROOT/'de-client/dist/pilot1/weyai-de-seat-boot_0.1.0-pilot1.zip')==delivery['archive_sha256'], 'activation archive pin')
    a,b=r['boots'];rows=r['final_rows'];need(len(rows)==len({m['id'] for m in rows})==4, 'distinct committed messages')
    for key in ('pid1_epoch','generation','run_marker','invocation'):
        need(a[key] and b[key] and a[key]!=b[key], 'no new '+key)
    need(a['namespaces']['pid']!=b['namespaces']['pid'], 'pid namespace')
    previous_seen=enrollment['last_seen']
    for i,boot in enumerate((a,b),1):
        dev=boot['device'];view=boot['web'];s=boot['service_state'];message,reply=rows[i*2-2:i*2]
        need(boot['release']==d and boot['worker_ppid']==1 and boot['fresh_run'] and boot['manager_gone'] and boot['invocation']==s['InvocationID'] and s['SubState']=='running' and s['NRestarts']=='0','not managed on this boot')
        need(all(enrollment[k]==dev[k] for k in ('computer','assignment','employee','device_count')) and dev['device_count']==1,'employee continuity')
        need(dev['last_seen']>boot['before_seen']>=previous_seen and all(boot['after'][k]>boot['before'][k] for k in ('sse','heartbeat')), 'stale online')
        need(boot['sql']==rows[:i*2] and boot['claim_rows']==i and boot['model']=={'requests':1,'matched':1},'execution and database')
        need(view['authMeId']==message['author']==pub['config_owner']=='A-backup' and reply['author']==dev['employee']=='A-sales','wrong author')
        need(view['room']==message['room']==reply['room']==r['room'] and view['origin']==message['id']==reply['quote'] and view['reply']==reply['id'] and message['quote'] is None,'wrong conversation or reference')
        need(view['quoteJump'] is True and view['chromiumSandbox'] is True,'web interaction')
        amounts=re.fullmatch(r'请汇总两笔合成金额：(\d{3})元和(\d{3})元，只返回合计。',message['body']);need(amounts is not None and reply['body']==f'合计{sum(map(int,amounts.groups()))}元。','wrong answer')
        previous_seen=dev['last_seen']
    return dict(boots=2, paired_devices=enrollment['device_count'], installs=pub['apply_count'], same_room=r['room'], committed=len(rows), answers=[x['body'] for x in rows if x['quote']], model=r['provider'], cleanup=w['cleanup_verified'])

if __name__=='__main__':
    print(json.dumps(check(json.loads(Path(sys.argv[1]).read_bytes())),ensure_ascii=False))
