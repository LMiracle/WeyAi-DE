"""Run explicitly with Python; no host listener or external network."""
import os, secrets, subprocess as sp, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def docker(*args, stdin=None):
    return sp.run(['docker', *args], input=stdin, cwd=ROOT, text=True, encoding='utf-8',
                  check=True, stdout=sp.PIPE, timeout=120).stdout.strip()


class Cumora(unittest.TestCase):
    def test_real_im(self):
        self.assertEqual(docker('context', 'show'), 'desktop-linux')
        name = 'im16-' + secrets.token_hex(8)
        tag = name + ':local'
        self.assertTrue((ROOT/'de-im/enterprise16/Dockerfile').is_file())
        docker('build','--network=none','--pull=false','-t',tag,'-f','de-im/enterprise16/Dockerfile','de-im')
        self.addCleanup(docker,'image','rm',tag)
        docker('volume','create',name)
        self.addCleanup(docker,'volume','rm',name)
        os.environ['DE_INTERNAL_TOKEN'] = secrets.token_hex(32)
        for phase in ('first','restart'):
            cid = docker('run','--pull=never','--network=none','-d','-v',name+':/state','-e','DE_INTERNAL_TOKEN',tag)
            try:
                print(docker('exec','-i',cid,'node','--input-type=module','-',phase,stdin=CHECK))
            except Exception:
                print(docker('logs','--tail','15',cid))
                raise
            finally:
                docker('stop',cid)
                docker('rm',cid)


CHECK = r'''
import assert from 'node:assert/strict'
import {createHash} from 'node:crypto'
const admin=process.env.DE_INTERNAL_TOKEN, base='http://127.0.0.1:8080'
const hash=s=>createHash('sha256').update(s).digest('hex')
const alice=hash(admin+'alice'), bob=hash(admin+'bob')
async function call(path,data,token=admin,expected=200,headers={}) {
  const r=await fetch(base+'/'+path,{method:data?'POST':'GET',headers:{'Content-Type':'application/json',Authorization:'Bearer '+token,...headers},body:data?JSON.stringify(data):undefined})
  assert.equal(r.status,expected,path+' '+r.status);return r.json()
}
for(let i=0;i<100;i++) {try {await call('health');break} catch {await new Promise(r=>setTimeout(r,200))}}
await call('health')
const sync=(tenant,token,active=true)=>call('sync',{tenant,name:'企业',members:[{id:'user',name:'成员',department:'研发',active,credentialHash:hash(token)}]})
const args={tenant:'A',employee:'emp',owner:'user',name:'张',role:'经理'}
if(process.argv[2]==='first') {
  await call('sync',{},alice,401)
  await sync('A',alice);await sync('B',bob)
  assert.equal((await call('member/me',{},alice)).tenant,'A')
  await call('member/history',{tenant:'A'},bob,403)
  const e=await call('enroll',args)
  for(const k of ['computer','assignment','token','group','direct','workspace']) assert.ok(e[k])
  const mid=(await call('member/send',{text:'群聊'},alice)).id
  const event=await call('runtime/de-group-events-v2/'+e.group+'/0',null,e.token,200,{'X-Company-Id':e.workspace})
  assert.equal(event.message.id,mid)
  const reply=await call('runtime/de-group-reply',{room:e.group,root:mid,sequence:event.message.sequence,messageVersion:event.basis.clock,memberVersion:event.basis.roster,text:'确认'},e.token,200,{'X-Company-Id':e.workspace})
  assert.equal(reply.ok,true)
  const posted=(await call('member/history',{},alice)).rows.at(-1)
  assert.equal(posted.quote,mid);assert.equal(posted.author,args.employee)
  assert.equal((await fetch(base+'/')).status,200)
  await sync('B',bob,false);await call('member/me',{},bob,401);await sync('B',bob)
  assert.deepEqual((await call('member/history',{},bob)).rows,[])
  await call('member/history',{employee:'emp'},bob,404)
  await call('send',{tenant:'A',member:'user',employee:'emp',text:'私聊',file:{name:'test.txt',mime:'text/plain',dataBase64:'YWJj'}})
} else {
  const history=await call('member/history',{employee:'emp'},alice)
  assert.equal(history.rows[0].body,'私聊')
  assert.equal((await call('member/download',{employee:'emp',mid:history.rows[0].id,index:0},alice)).data,'YWJj')
  const e=await call('enroll',args)
  const cli=await call('runtime/cli',{argv:['messages',e.direct,'--json']},e.token,200,{'X-Company-Id':e.workspace})
  const row=JSON.parse(cli.text)[0]
  assert.equal(row.attachments.length,1)
  assert.equal(row.author_id,args.owner)
  const attachment='runtime/de-incoming/'+history.rows[0].id
  const headers={'X-Company-Id':e.workspace}
  assert.equal((await call(attachment,null,e.token,200,headers)).data,'YWJj')
  await call('runtime/de-incoming/m-missing',null,e.token,404,headers)
  await call(attachment,null,alice,401,headers)
  const other=await call('enroll',{...args,tenant:'B',employee:'empB'})
  await call(attachment,null,other.token,404,{'X-Company-Id':other.workspace})
  assert.equal((await call('member/me',{},alice)).people[0].id,args.employee)
  assert.equal((await call('history',{tenant:'A',member:'user'})).rows[0].body,'群聊')
  await sync('A',alice,false);await call('member/history',{},alice,401)
  await call('retire',args)
  const r=await fetch(base+'/runtime/de-group-events-v2/'+e.group+'/0',{headers:{Authorization:'Bearer '+e.token,'X-Company-Id':e.workspace}})
  assert.ok([401,403,404].includes(r.status))
}
console.log(process.argv[2]+' PASS')
'''
if __name__ == '__main__': unittest.main()
