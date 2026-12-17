import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'de-client/runtime16'))
from runtime16 import preset
class Skill(unittest.TestCase):
    def test_versions(self):
        v1='skill:sales-handoff@1.0.0';v2='skill:sales-handoff@1.1.0'
        items=preset('test',[v2])['config']['plugins']
        self.assertEqual(items[1]['config']['customSkillDirs'],['/opt/de-sales-v2'])
        with self.assertRaises(ValueError):preset('test',[v1,v2])
    def test_scope(self):
        items=preset('test',['skill:sales-handoff@1.0.0'])['config']['plugins']
        self.assertEqual([i['id'] for i in items],['persona','skill-filesystem','tool-skill'])
        self.assertFalse(items[1]['config']['includeDefaultRoots'])
        self.assertEqual(items[1]['config']['customSkillDirs'],['/opt/de-skills'])
        self.assertEqual(len(preset('test',[])['config']['plugins']),1)
        for k in ['tool-skill','skill-filesystem','skill:sales-handoff@2.0.0']:
            with self.assertRaises(ValueError):preset('test',[k])
if __name__=='__main__':unittest.main()
