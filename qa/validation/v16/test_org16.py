import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'de-server' / 'tenant'))
from org16 import Org
from store import Store

ROOT = 'synthetic-platform-test-token'


class OrgTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'org.sqlite'
        self.org = Org(self.path, ROOT)
        self.call = self.org.dispatch

    def team(self, name):
        t = self.call(ROOT, 'createTenant', dict(name=name, adminName=name+'管理员'))
        d = self.call(t['token'], 'createDepartment', dict(name='研发'))['id']
        m = self.call(t['token'], 'createMember', dict(name=name+'员工', department=d))
        return t, d, m

    def test_bootstrap_and_secrets(self):
        self.assertEqual(self.org.auth(ROOT)['role'], 'platform')
        self.assertEqual(self.call(ROOT, 'state', {}), dict(tenants=[], departments=[], members=[]))
        t, _, m = self.team('甲')
        reopened = Org(self.path, 'alternate-bootstrap')
        for bad in ['alternate-bootstrap', '', None, 'bogus']:
            with self.assertRaisesRegex(ValueError, '^FORBIDDEN$'):
                reopened.auth(bad)
        self.assertEqual(reopened.auth(ROOT), self.org.auth(ROOT))
        self.assertEqual(reopened.auth(t['token'])['role'], 'admin')
        self.assertEqual(reopened.auth(m['token']), dict(id=m['id'], tenant=t['id'], name='甲员工', role='member'))
        for key in [ROOT, t['token'], m['token']]:
            self.assertNotIn(key.encode(), self.path.read_bytes())
            self.assertNotIn('token', str(self.call(key, 'state', {})))

    def test_hierarchy_move_and_live_revocation(self):
        t, d, m = self.team('甲')
        admin = t['token']
        peer = Org(self.path, ROOT)
        child = self.call(admin, 'createDepartment', dict(parent=d, name='测试'))['id']
        self.call(admin, 'moveMember', dict(id=m['id'], department=child))
        state = peer.dispatch(admin, 'state', {})
        self.assertEqual(state['departments'][-1]['parent'], d)
        self.assertEqual(state['members'][0]['department'], child)
        self.call(admin, 'setMember', dict(id=m['id'], active=False))
        with self.assertRaisesRegex(ValueError, '^FORBIDDEN$'):
            peer.auth(m['token'])
        self.call(ROOT, 'setTenant', dict(id=t['id'], active=False))
        self.assertIs(self.call(ROOT, 'state', {})['tenants'][0]['active'], False)
        with self.assertRaisesRegex(ValueError, '^FORBIDDEN$'):
            peer.dispatch(admin, 'createDepartment', dict(name='x'))
        self.call(ROOT, 'setTenant', dict(id=t['id'], active=True))
        with self.assertRaisesRegex(ValueError, '^FORBIDDEN$'):
            peer.auth(m['token'])
        self.call(admin, 'setMember', dict(id=m['id'], active=True))
        Store(self.path).enable(t['id'], False)
        for token in [admin, m['token']]:
            with self.assertRaisesRegex(ValueError, '^FORBIDDEN$'):
                peer.auth(token)
        Store(self.path).enable(t['id'], True)
        self.assertEqual(peer.auth(m['token'])['tenant'], t['id'])
        Store(self.path).grant(t['id'], peer.auth(admin)['id'], 'viewer')
        with self.assertRaisesRegex(ValueError, '^FORBIDDEN$'):
            peer.auth(admin)

    def test_reciprocal_isolation(self):
        a, b = self.team('甲'), self.team('乙')
        for (t, d, m), (other, foreign, victim) in [(a,b), (b,a)]:
            admin = t['token']
            before = self.call(admin, 'state', {})
            self.assertEqual([r['id'] for r in before['tenants']], [t['id']])
            self.assertEqual([r['id'] for r in before['departments']], [d])
            self.assertEqual([r['id'] for r in before['members']], [m['id']])
            for op, args in [('createDepartment', dict(name='x', parent=foreign)),
                             ('createMember', dict(name='x', department=foreign)),
                             ('moveMember', dict(id=m['id'], department=foreign)),
                             ('moveMember', dict(id=victim['id'], department=d)),
                             ('setMember', dict(id=victim['id'], active=False))]:
                with self.assertRaisesRegex(ValueError, '^NOT_FOUND$'):
                    self.call(admin, op, args)
            self.assertEqual(before, self.call(admin, 'state', {}))
            self.assertEqual(self.org.auth(victim['token'])['tenant'], other['id'])

    def test_member_projection_and_write_denials(self):
        t, d, m = self.team('甲')
        self.team('乙')
        self.call(t['token'], 'createDepartment', dict(name='财务'))
        self.call(t['token'], 'createMember', dict(name='同事', department=d))
        state = self.call(m['token'], 'state', {})
        for group, key in [('tenants', t['id']), ('departments', d), ('members', m['id'])]:
            self.assertEqual([row['id'] for row in state[group]], [key])
        for op, args in [('createMember', dict(name='x', department=d)),
                         ('moveMember', dict(id=m['id'], department=d)),
                         ('setMember', dict(id=m['id'], active=False))]:
            with self.assertRaisesRegex(ValueError, '^FORBIDDEN$'):
                self.call(m['token'], op, args)
        self.assertEqual(self.call(m['token'], 'state', {}), state)

    def test_no_bootstrap_over_existing_tenants(self):
        other = self.path.with_name('legacy.sqlite')
        Store(other).provision('org', '原组织', 'workspace', 'admin')
        with self.assertRaisesRegex(ValueError, '^BOOTSTRAP_REQUIRES_EMPTY_DIRECTORY$'):
            Org(other, ROOT)

    def test_role_matrix_and_validation(self):
        t, d, m = self.team('甲')
        for key in [t['token'], m['token']]:
            for op, args in [('createTenant', dict(name='x', adminName='y')),
                             ('setTenant', dict(id=t['id'], active=False))]:
                with self.assertRaisesRegex(ValueError, '^FORBIDDEN$'):
                    self.call(key, op, args)
        for key in [ROOT, m['token']]:
            with self.assertRaisesRegex(ValueError, '^FORBIDDEN$'):
                self.call(key, 'createDepartment', dict(name='x'))
        for op, body in [('setMember', dict(id=m['id'], active='false')),
                         ('createDepartment', dict(name=' ')),
                         ('createMember', dict(name='x', department=d, role='admin')),
                         ('state', dict(tenant='fake')), ('unknown', {})]:
            with self.assertRaises(ValueError):
                self.call(t['token'], op, body)
        self.assertEqual(self.org.auth(m['token'])['role'], 'member')


if __name__ == '__main__':
    unittest.main()
