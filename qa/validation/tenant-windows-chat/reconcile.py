"""Reconcile a completed synthetic run from the retained receipt; never start a service."""
import hashlib
import json
from pathlib import Path
import re
import sys


def verify(run):
    if not re.fullmatch('[0-9a-f]{16}',run):
        raise ValueError('RUN_ID')
    path=Path(__file__).resolve().parent/'evidence'/run/'receipt.json'
    raw=path.read_bytes()
    receipt=json.loads(raw)
    windows,obs=receipt['windows'],receipt['observations']
    control,browser,worker=windows['installed'],obs['browser'],obs['worker']
    storage=obs['read_only_reconciliation']
    target=control['target']
    pin=control['config_sha256']
    assert receipt['nonce']==run and target['tenant']=='windows-chat-'+run
    assert receipt['sources_unchanged'] is True and all(receipt['cleanup'].values())
    assert windows['approval']['target']==obs['launcher_input']['target']==worker['target']==target
    assert windows['approval']['authorized']==obs['launcher_input']['digest']==worker['digest']==pin
    assert windows['inodes']==obs['launcher_input']['inodes']
    assert windows['inodes']['config']==obs['strict_broker_inode_view']['config']==worker['signed_config']
    assert worker['config_mount_readonly'] is True and worker['uid']==windows['inodes']['config']['uid']!=0
    assert worker['cwd']=='/state' and worker['state']['uid']==worker['uid']
    starts=[c for c in obs['receiver_calls'] if c['op']=='activate']
    assert len(starts)==1 and starts[0]['signed'] and starts[0]['ack']==dict(state='start_requested',digest=pin)
    assert browser['activate_posts']==browser['message_posts']==1
    assert browser['start_http']==browser['message_http']==202 and browser['link_http']==303
    assert browser['member']==dict(id='A-backup',role='member',workspace=target['workspace'])
    assert storage['initial_heartbeat']['computer']==storage['actual_heartbeat']['computer']
    assert storage['actual_heartbeat']['employee']==target['employee'] and storage['successful_heartbeats']>=1
    assert storage['actual_heartbeat']['last_seen']>storage['initial_heartbeat']['last_seen']
    rows=storage['sql']
    assert rows==storage['member'] and len(rows) in (1,2)
    assert rows[0]['id']==browser['origin'] and rows[0]['author']==browser['member']['id'] and rows[0]['quote'] is None
    assert obs['worker_sql']['claimed']==[rows[0]['id']]
    if len(rows)==2:
        assert rows[1]['id']==browser['reply'] and rows[1]['room']==rows[0]['room']
        assert rows[1]['author']==worker['target']['employee'] and rows[1]['quote']==rows[0]['id']
    else:
        assert obs['worker_sql']['anchor']==[] and not receipt['full_pass']
    return dict(read_only=True,receipt_sha256=hashlib.sha256(raw).hexdigest(),run=run,
                original_exit=receipt['exit'], full_pass=receipt['full_pass'], instance=target['instance'],
                digest=pin,room=rows[0]['room'],origin=rows[0]['id'], reply=rows[1]['id'] if len(rows)==2 else None,
                model_requests=len(obs['model']['requests']), first_unpassed=receipt['first_unpassed'])


if __name__=='__main__':
    if len(sys.argv)!=2 or not __debug__:
        raise SystemExit('usage: python -B qa/validation/tenant-windows-chat/reconcile.py RUN_ID')
    print(json.dumps(verify(sys.argv[1]),ensure_ascii=False))
