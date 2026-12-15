"""Read-only replay: never start a service, re-enroll a device or resend a message."""
import hashlib, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STAGES = ['installed', 'configured', 'socket_only', 'auto_activated', 'im_readback', 'stopped']
PASS = 'PASS_PRIVATE_SYSTEMD_IM_ACTIVATION'


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def observations(events):
    need([x['stage'] for x in events] == STAGES, 'ACTIVATION_STAGES_MISSING')
    install, cfg, before, live, im, stop = [x['data'] for x in events]
    need(cfg['release'] == install['release'] == live['worker']['ready']['release'], 'RELEASE_MISMATCH')
    need(cfg['auth_modes'] == ['0600', '0600'] and cfg['manager_authenticated'], 'PRIVATE_MANAGER_OR_INPUT')
    ino = before['socket_inode']; addr = '127.0.0.1:18443'
    need(before['listener'] == addr and ino > 0 and before['pid1_owns_listener'] and before['worker_net_listens'] and not before['egress_listens'] and not before['im_net_listens'], 'LISTENER_OWNER')
    need(before['unit_state'] == ['active', 'listening'] and before['service_state'] == ['inactive', 'dead', '0'] and before['worker_pid'] == '0' and before['origin_requests'] == 0, 'NOT_DEMAND_ACTIVATED')
    need(live['actions'] == [['start','qa.target'],['start','weyai-de-im-link.socket'],['start','weyai-de-worker.service']], 'MANUAL_START_OR_CONNECT')
    need(live['fd3_inode'] == ino and live['listener'] == addr and live['socket_state'] == ['active','running'], 'NOT_MANAGER_FD')
    need(live['main_pid'] > 1 and live['parent_pid'] == 1 and live['caps_zero'] and live['no_new_privs'] and live['dynamic_uid'] not in (0,live['worker']['uid']) and live['dynamic_uid'] > 0, 'SERVICE_IDENTITY')
    need(len(set(cfg['net'].values())) == 3 and live['link_net'] == cfg['net']['egress'] and live['worker_net'] == cfg['net']['worker'] and live['worker_interfaces'] == ['lo'], 'NETWORK_MISMATCH')
    need(live['credentials'] == ['binding','ca','release'] and live['credential_bytes_match'] and live['credential_read_only'] and live['hashes'] == cfg['hashes'], 'WRONG_CREDENTIAL_OR_SOURCE')
    who = live['worker']['ready']; db = im['placement']; need(who['im_online'] is True and who['computer']==cfg['computer']==db['computer'] and who['target']['employee']==db['employee']=='A-sales' and who['target']['tenant']==db['org']=='A' and db['active'] and im['exact_placement'] and im['local_scope_rows']==1, 'IM_IDENTITY')
    need(im['origin']['mint']==1 and im['origin']['whoami_cli']>0 and im['origin']['wake']==1 and im['origin']['heartbeat']>=1 and db['status']=='online' and db['version']=='weyai-de-resident/1' and im['upstream_eof_before_stop'] is False and im['business_origins']==0, 'ONLINE_NOT_OBSERVED')
    need(stop['all_inactive'] and stop['port_closed'] and stop['boot_unchanged'], 'TEARDOWN')


def verify(directory):
    r=json.loads((directory/'receipt.json').read_bytes());e=[json.loads(l) for l in (directory/'events.jsonl').read_bytes().splitlines()]
    observations(e);need(r['exit']==0 and r['status']==PASS and r['scope_collected'] and r['host_unchanged'] and r['inputs_unchanged'], 'OUTER_RECEIPT')
    need(r['events_sha256']==hashlib.sha256((directory/'events.jsonl').read_bytes()).hexdigest(),'EVENT_DRIFT')
    for path, meta in r['inputs'].items():
        p=(ROOT/path).resolve();need(ROOT in p.parents and p.stat().st_size == meta['size'], 'INPUT_SIZE')
        with p.open('rb') as f: need(hashlib.file_digest(f,'sha256').hexdigest()==meta['sha256'],'INPUT_DRIFT')
    return {'status':r['status'],'stages':len(e),'inputs':len(r['inputs']),'device':e[1]['data']['computer'],'listener_fd3':e[3]['data']['fd3_inode']}

if __name__=='__main__':
    try: print(json.dumps(verify(Path(sys.argv[1]))))
    except (ValueError,KeyError,FileNotFoundError) as ex:sys.exit(str(ex))
