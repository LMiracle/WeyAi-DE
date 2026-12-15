"""One installed profile and its pre-seeded Cumora employee, in private WSL PID 1.

The parent relay enforces the profile's capability. The guest model mailbox
and official member Web bridge retain the live seat's wire protocol.
"""
from contextlib import ExitStack, redirect_stdout
import json
from pathlib import Path
import stat
import sys
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parent))
import delivery as d
import live_release as lr
from live_relay import Mailbox, listener
from live_seat import OWNER
from live_web_inner import NativeWeb
from onboard_bootstrap import require_scope
from seat import require, error_code


ORG, EMPLOYEE = 'A', 'A-sales'
PROFILE = d.SLOT.parent / 'onboard-profile.json'
ASCII_NAME = frozenset('ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 _-')


def validate_config(config):
    require(type(config) is dict and set(config) == {'name', 'server', 'capability'}, 'BAD_CONFIG')
    name = config['name']
    require(type(name) is str and 1 <= len(name) <= 24 and name == name.strip(' ') and all(
        ch in ASCII_NAME or ch == '〇' or unicodedata.name(ch, '').startswith(
            ('CJK UNIFIED IDEOGRAPH-', 'CJK COMPATIBILITY IDEOGRAPH-')) for ch in name), 'BAD_CONFIG')
    require(config['server'] == 'wsl-local' and config['capability'] in ('weekly', 'intro'), 'BAD_CONFIG')
    return dict(config)


def profile_bytes(config, base, live):
    require(all(type(x) is str and d.SHA.fullmatch(x) for x in (base, live)), 'ONBOARD_DIGEST')
    return d._canon(dict(schema=1, org=ORG, employee=EMPLOYEE, owner=OWNER,
                         config=validate_config(config), base=base, live=live))


def installed_config(approved):
    raw = d._read(PROFILE, 4096, 'PROFILE_READBACK')
    attrs = PROFILE.lstat()
    require(attrs.st_uid == 0 and stat.S_IMODE(attrs.st_mode) == 0o444 and
            d._sha(raw) == approved['profile'], 'PROFILE_READBACK')
    cfg = json.loads(raw)['config']
    require(raw == profile_bytes(cfg, approved['base'], approved['live']), 'PROFILE_READBACK')
    return cfg


def display_name(im):
    """Cross-check the stored agent against the member's official roster and DM title."""
    stored = im._query("""SELECT to_json(name) FROM participants
        WHERE company_id='A' AND id='A-sales' AND kind='agent' AND departed_at IS NULL""")
    _, roster = im._api(OWNER, '/api/participants')
    _, chats = im._api(OWNER, '/api/conversations')
    people = [p['name'] for p in roster if p['id'] == EMPLOYEE and p['kind'] == 'agent']
    titles = [c['title'] for c in chats if c['id'] == im.rooms[OWNER] and c['kind'] == 'direct'
              and set(c['members']) == {OWNER, EMPLOYEE}]
    require(type(stored) is str and bool(stored) and people == titles == [stored], 'CUMORA_NAME_READBACK')
    return stored


def ssh_verified(receipt, base):
    target = receipt['actual_install']['target']
    return (receipt['status'] == 'installed_verified' and receipt['actual_install']['verified'] is True
            and receipt['installed_digest'] == receipt['approval_digest'] == base
            and receipt['owner'] == OWNER and target['tenant'] == ORG and target['employee'] == EMPLOYEE
            and type(receipt['apply_count']) is int and receipt['apply_count'] == 1
            and receipt['base_ssh_verbs'] == d._SSH_VERBS and
            receipt['transport']['base'] == 'pinned-loopback-openssh')


class Onboarding:
    def __init__(self, im, stack, box, model_base, admin):
        self.im, self.stack, self.box, self.model_base, self.admin = im, stack, box, model_base, admin
        self.reviewed = self.raw = self.snapshot = self.native = self.slot = None
        self.started = False

    def seals(self, cfg):
        base = d.review(OWNER, self.im)['release']
        live = d._sha(d._canon(lr.inputs(base)))
        raw = profile_bytes(cfg, base, live)
        return {'base': base, 'live': live, 'profile': d._sha(raw)}, raw

    def review(self, msg):
        require(not self.started, 'ALREADY_STARTED')
        require(set(msg) == {'op', 'config'}, 'BAD_CONFIG')
        self.reviewed, self.raw = self.seals(validate_config(msg['config']))
        return self.reviewed

    def deploy(self, msg):
        require(self.reviewed and not self.started and msg == {'op': 'deploy', **self.reviewed}, 'APPROVAL_REQUIRED')
        base, live = self.reviewed['base'], self.reviewed['live']
        cfg = json.loads(self.raw)['config']
        require(self.seals(cfg) == (self.reviewed, self.raw), 'APPROVAL_REQUIRED')
        # The native account exists before dispatch. Install/pair/start, not account creation.
        pending = self.im._query("""SELECT to_json(computer_id IS NULL) FROM participants
            WHERE company_id='A' AND id='A-sales' AND kind='agent' AND departed_at IS NULL""")
        require(pending is True, 'CUMORA_NOT_PRESEEDED')
        self.started = True  # No replay after any installation action, including an ambiguous failure.
        d.approve(OWNER, self.im, base)
        lr.approve(base, live)
        slot, release, receipt = d.install(OWNER, self.im)
        require(release == base and ssh_verified(receipt, base), 'BASE_READBACK')
        info = lr.install(slot, base)
        require(info['release'] == live, 'LIVE_READBACK')

        d._put(PROFILE, self.raw)
        saved = installed_config(self.reviewed)
        _, updated = self.im._api(self.admin, '/api/agents/A-sales', method='PUT', body={'name': saved['name']})
        require(updated.get('ok') is True and display_name(self.im) == saved['name'], 'CUMORA_NAME_READBACK')

        # Same pinned installed live layer, not the working-tree worker.
        sys.path.insert(0, str(info['layer']))
        try:
            import live_worker
        finally:
            sys.path.remove(str(info['layer']))
        require(Path(live_worker.__file__).resolve() == info['layer'] / 'live_worker.py', 'LIVE_SOURCE')
        snapshot = self.stack.enter_context(live_worker.serve(self.im, OWNER, slot, base, self.model_base))
        current = snapshot()
        require(current['online'] is True and self.binding() == dict(
            device=current['device'], employee=EMPLOYEE, org=ORG, heartbeat=True), 'ONBOARD_ACTIVATION')
        self.slot, self.snapshot = slot, snapshot
        return {**current, 'account_preseeded': True, 'activation': 'activated'}

    def binding(self):
        return self.im._query("""SELECT json_build_object('device',c.id,'employee',p.id,'org',p.company_id,
            'heartbeat',c.last_seen_at IS NOT NULL) FROM participants p JOIN computers c
            ON c.id=p.computer_id AND c.company_id=p.company_id
            WHERE p.company_id='A' AND p.id='A-sales' AND c.revoked_at IS NULL""")

    def audit(self):
        require(self.snapshot is not None, 'OFFLINE')
        base = self.reviewed['base']
        cfg = installed_config(self.reviewed)
        name = display_name(self.im)
        require(name == cfg['name'], 'CUMORA_NAME_READBACK')
        verified = ssh_verified(d.check(self.slot, base), base)
        require(verified, 'BASE_READBACK')
        require(lr.verify_live(self.slot, base)['release'] == self.reviewed['live'], 'LIVE_READBACK')
        rows = self.im.sql(self.im.rooms[OWNER])
        require(rows == self.im.view(OWNER, self.im.rooms[OWNER]), 'HISTORY_READBACK')
        return dict(worker=self.snapshot(), binding=self.binding(), rows=rows, **self.reviewed,
                    config=cfg, display_name=name, ssh_verified=verified, account_preseeded=True)

    def handle(self, msg):
        require(type(msg) is dict, 'BAD_REQUEST')
        op = msg.get('op')
        if op == 'review':
            return self.review(msg)
        if op == 'deploy':
            return self.deploy(msg)
        if op == 'audit':
            return self.audit()
        if op == 'native_web':
            if self.native is None:
                self.native = NativeWeb(self.im)
                self.stack.callback(self.native.close)
            return self.native.handle(msg)
        if op == 'model_take':
            return self.box.take()
        if op == 'model_finish':
            return self.box.finish(msg['id'], msg['result'])
        raise ValueError('UNKNOWN_OPERATION')


def emit(output, frame):
    print('@demo ' + json.dumps(frame, ensure_ascii=True, separators=(',', ':')), file=output, flush=True)


def main():
    require_scope()
    import people
    import publish
    import worker

    output = sys.stdout
    with ExitStack() as stack, redirect_stdout(sys.stderr):
        worker.preinstall()
        worker.verify_sandbox()
        publish.isolated()
        im = stack.enter_context(people.company())
        box = Mailbox()
        rpc = Onboarding(im, stack, box, stack.enter_context(listener(box)), people.ADMIN)
        emit(output, {'event': 'ready', 'data': {'phase': 'draft'}})
        while line := sys.stdin.buffer.readline((4 << 20) + 1):
            if len(line) > 4 << 20 or not line.endswith(b'\n'):
                break
            try:
                msg = json.loads(line)
                if msg == {'op': '_stop'}:
                    break
                data = rpc.handle(msg)
            except Exception as exc:
                emit(output, {'ok': False, 'error': error_code(exc)})
            else:
                emit(output, {'ok': True, 'data': data})


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        emit(sys.stdout, {'event': 'failed', 'error': error_code(exc)})
        sys.exit(2)
