"""Historical resource references belong to one saved profile, never to the actor or another seat."""
from pathlib import Path
import json,sys,unittest
HERE=Path(__file__).resolve().parent;sys.path.insert(0,str(HERE.parent/'tenant-profile'));import test_onboarding as fixture

def seed(f):
    s=f.s
    for kind,code in [('group','g'),('skill','old'),('skill','keep'),('plugin','plug')]:s.resource('alpha',kind,code,'名称-'+code)
    p=f.profile|dict(groups=['g'],skills=['old','keep'],plugins=['plug']);s.save('admin','alpha','emp',1,p);pin=s.freeze('admin','alpha','emp',2)['digest']
    s.provision('beta','第二企业','other-ws','beta-admin');s.resource('beta','skill','old','仅限乙企业私有名称')
    for kind,code in [('owner','owner'),('host','target'),('group','g'),('skill','old'),('plugin','plug')]:s.resource('alpha',kind,code,'名称-'+code,False)
    return p,pin

class Resources(unittest.TestCase):
    def setUp(self):
        self.f=f=fixture.SingleSession('test_unregistered_has_no_install_or_start');f.setUp();self.addCleanup(f.doCleanups);self.p,self.pin=seed(f)
    def put(self,p,rev=2):return self.f.req(self.f.route,dict(profile=p,revision=rev))
    def test_retained_items_are_visible_only_in_same_employee_detail(self):
        f=self.f;status,v=f.req(f.route);self.assertEqual(status,200);rows=v['unavailable_resources'];self.assertEqual({(r['field'],r['id'],r['state']) for r in rows},{('owner','owner','disabled'),('host','target','disabled'),('groups','g','disabled'),('skills','old','disabled'),('plugins','plug','disabled')});self.assertTrue(all(r['name']=='名称-'+r['id'] for r in rows));self.assertNotIn('仅限乙企业',str(rows));self.assertEqual([x['id'] for x in f.req('/api/tenants/alpha')[1]['directory']['skill']],['keep']);self.assertEqual(f.req('/api/tenants/beta/employees/emp')[0],404)
    def test_unrelated_edit_retains_all_unavailable_refs_but_freeze_download_deploy_refused(self):
        f=self.f;self.assertEqual(f.req(f.route+'/candidate/'+self.pin)[0],409);self.assertEqual(f.req(f.route+'/deploy',{'digest':self.pin}),(409,{'error':'RESOURCE_UNAVAILABLE'}));self.assertEqual(self.put(self.p|dict(rules='更新文字')),(200,{'revision':3}));self.assertEqual(f.req(f.route)[1]['profile'],self.p|dict(rules='更新文字'));self.assertEqual(f.req(f.route+'/freeze',{'revision':3}),(409,{'error':'RESOURCE_UNAVAILABLE'}));self.assertFalse(f.p.ops)
    def test_missing_directory_entry_retains_id_not_foreign_label(self):
        f=self.f
        with f.s.tx(True) as db:db.execute("DELETE FROM directory WHERE org='alpha' AND kind='skill' AND id='old'")
        item=next(x for x in f.req(f.route)[1]['unavailable_resources'] if x['id']=='old');self.assertEqual(item,dict(field='skills',id='old',state='missing',name=None));self.assertEqual(self.put(self.p|dict(name='保留历史引用'))[0],200)
    def test_no_new_unavailable_reference_even_if_known_from_another_slot_or_kind(self):
        f=self.f;f.s.resource('alpha','skill','unassigned','停用但不属于员工',False)
        for vals in (['unassigned'],['plug'],['old','old']):self.assertNotEqual(self.put(self.p|dict(skills=vals))[0],200)
        self.assertEqual(f.req('/api/tenants/alpha/employees/new',dict(revision=0,profile=self.p))[0],409);self.assertEqual(f.req(f.route)[1]['revision'],2)
    def test_omitted_disabled_resource_requires_exact_removal_intent(self):
        f=self.f;profile=self.p|dict(skills=['keep']);base=dict(profile=profile,revision=2)
        for payload in [base,base|{'remove_unavailable':[{'field':'plugins','id':'plug'}]},base|{'remove_unavailable':[{'field':'skills','id':'old'},{'field':'skills','id':'old'}]}]:
            self.assertNotEqual(f.req(f.route,payload)[0],200);self.assertEqual(f.req(f.route)[1]['profile'],self.p)
        self.assertEqual(f.req(f.route,base|{'remove_unavailable':[{'field':'skills','id':'old'}]})[0],200)
    def test_directory_disable_after_open_cannot_be_silently_dropped(self):
        f=self.f;v=f.req(f.route)[1];self.assertNotIn('keep',[x['id'] for x in v['unavailable_resources']]);f.s.resource('alpha','skill','keep','仍是原技能',False)
        self.assertEqual(self.put(self.p|dict(skills=['old'])),(409,{'error':'RESOURCE_REMOVAL_CHANGED'}));self.assertEqual(f.req(f.route)[1]['revision'],2)
    def test_explicit_repair_and_reenable_without_resurrecting_removed_selection(self):
        f=self.f;f.s.resource('alpha','owner','new-owner','新负责人');f.s.resource('alpha','host','new-host','新主机');p=self.p|dict(owner='new-owner',host='new-host',skills=['keep'],groups=[],plugins=[]);old=f.req(f.route)[1]['unavailable_resources'];self.assertEqual(f.req(f.route,dict(revision=2,profile=p,remove_unavailable=[{'field':x['field'],'id':x['id']} for x in old]))[0],200);self.assertEqual(f.req(f.route)[1]['unavailable_resources'],[]);self.assertEqual(self.put(p|dict(skills=['old','keep']),3)[0],409);self.assertEqual(f.req(f.route+'/freeze',{'revision':3})[0],200);f.s.resource('alpha','skill','old','重新启用');self.assertEqual(f.req(f.route)[1]['profile']['skills'],['keep']);self.assertFalse(f.p.ops)
    def test_frozen_docker_employee_still_opens_for_repair_without_host_probe(self):
        from unittest.mock import patch
        f=self.f
        with f.s.tx(True) as db:db.execute('INSERT INTO docker_seats(org,employee,engine_id,relay_id,boot_volume,binding) VALUES(?,?,?,?,?,?)',('alpha','emp','synthetic-engine','f'*64,'test-boot','{}'))
        with patch('docker_control.make_target',side_effect=AssertionError('no host probe')) as target:
            status,detail=f.req(f.route);self.assertEqual(status,200);self.assertIsNone(detail['docker']);self.assertEqual(detail['digest'],self.pin);self.assertEqual(len(detail['unavailable_resources']),5);target.assert_not_called()
    def test_viewer_and_stale_edits_do_not_modify_original(self):
        f=self.f;self.assertEqual(self.put(self.p|dict(name='冲突'),1),(409,{'error':'REVISION_CHANGED'}));f.s.grant('alpha','admin','viewer');self.assertEqual(self.put(self.p)[0],403);self.assertEqual(f.req(f.route)[1]['profile'],self.p)
if __name__=='__main__':unittest.main()
