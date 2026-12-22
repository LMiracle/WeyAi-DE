import unittest
from datetime import datetime, timezone
import test_oneclick51
from schedule53 import Schedules, next_due


def stamp(s):return int(datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp())


class Schedule(unittest.TestCase):
    def setUp(self):
        self.fx=test_oneclick51.OneClick();self.fx.setUp();self.addCleanup(self.fx.doCleanups)
        self.now=stamp('2026-12-20T16:00:00');self.free=True;self.e=self.fx.e
        self.body=dict(tenantId='test',id=self.e,revision=0,enabled=True,weekday=-1,at='00:05')
        self.boot()
    def boot(self):self.s=Schedules(self.fx.u,lambda t,e:self.free,lambda:self.now)
    def read(self):return self.s.get('test',self.e)
    def test_calendar(self):
        self.assertEqual(next_due(self.now,'00:05',-1),self.now+300)
        self.assertEqual(next_due(self.now+300,'00:05',0),self.now+300+7*86400)
        self.assertEqual(next_due(self.now,'23:59',6),stamp('2026-12-27T15:59:00'))
    def test_default_validation_and_stale(self):
        self.assertFalse(self.read()['enabled'])
        for bad in [dict(at='25:00'),dict(weekday=True),dict(weekday=7),dict(enabled=1),dict(tenantId='other')]:
            with self.assertRaises(ValueError):self.s.save('test',dict(self.body,**bad))
        self.s.save('test',self.body)
        with self.assertRaises(ValueError):self.s.save('test',self.body)
        self.assertFalse(self.s.get('other',self.e)['enabled'])
    def test_delayed_catchup_once(self):
        self.s.save('test',self.body);self.now+=86400*4+301;self.free=False;self.s.tick()
        self.assertEqual(self.read()['reason'],'NODE_BUSY');self.assertEqual(len(self.fx.q.jobs),1)
        self.boot();self.free=True;self.s.tick();self.assertEqual(len(self.fx.q.jobs),1)
        self.now+=60;self.s.tick();self.boot();self.s.tick()
        self.assertEqual(len(self.fx.q.jobs),2);self.assertEqual(self.read()['nextDue'],self.now+86400-61)
        self.fx.ack('paused');self.fx.ack('snapshotted');self.fx.ack('running');self.s.tick()
        self.assertEqual(self.read()['lastStage'],'done');self.assertEqual(len(self.fx.q.jobs),4)
    def test_disable_while_waiting(self):
        self.s.save('test',self.body);self.free=False;self.now+=301;self.s.tick()
        self.s.save('test',dict(self.body,enabled=False,revision=1));self.free=True;self.now+=86400;self.s.tick()
        self.assertIsNone(self.read()['nextDue']);self.assertEqual(len(self.fx.q.jobs),1)
    def test_revoked(self):
        self.s.save('test',self.body);self.fx.allowed=False;self.now+=301;self.s.tick()
        self.assertEqual(self.read()['reason'],'FORBIDDEN');self.assertEqual(len(self.fx.q.jobs),1)
    def test_crash_after_dispatch(self):
        self.s.save('test',self.body);self.now+=301;start=self.fx.u.backup
        def crash(t,b):start(t,b);raise RuntimeError('interrupted')
        self.fx.u.backup=crash
        with self.assertRaises(RuntimeError):self.s.tick()
        self.fx.u.backup=start;self.boot();self.s.tick()
        self.assertEqual(len(self.fx.q.jobs),2);self.assertGreater(self.read()['nextDue'],self.now)
