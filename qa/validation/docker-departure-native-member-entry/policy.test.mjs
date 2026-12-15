import assert from 'node:assert/strict'
import {createHash,randomBytes} from 'node:crypto'
import {makeMemberGate} from '../../../de-im/retirement-fence/member-entry/listener.mjs'
const token=randomBytes(32).toString('base64url'), sha=x=>createHash('sha256').update(x).digest('hex')
const config={workspace:'ws',room:'old.room-1',memberPin:sha(token),until:1050}
let clock=1000
const base='/api/conversations/old.room-1/messages?limit=100'
const headers=['Host','localhost','X-Company-Id','ws','Authorization','Bearer '+token,'Accept','application/json','Cache-Control','no-store','Accept-Encoding','identity','Connection','close']
function req(path=base,extra={}){return {method:'GET',url:path,rawHeaders:[...headers],...extra}}
const make=()=>makeMemberGate(config,()=>clock)
const cases={
 exact(){const gate=make();for(const path of ['/api/auth/me',base,base+'&before=2',base+'&before=2147483647'])assert.equal(gate(req(path)),true)},
 routes(){const gate=make();for(const path of ['/api/conversations','/runtime','/api/agents/e','/api/computers',base.replace('old.room-1','other'),base.replace('old.room-1','oldXroom-1'),base.replace('limit=100','limit=99'),base+'&before=0',base+'&before=02',base+'&before=2147483648',base+'&before=1&extra=1',base.replace('old.room-1','old%2eroom-1')])assert.equal(gate(req(path)),false)},
 principals(){const gate=make();for(const rawHeaders of [headers.filter(x=>x!=='Authorization'),headers.map(x=>x==='ws'?'B':x),headers.map(x=>x.startsWith('Bearer ')?'Bearer '+randomBytes(32).toString('base64url'):x),[...headers,'authorization','Bearer '+token],[...headers,'X-Company-Id','ws'],[...headers,'Cookie','x=y'],[...headers,'X-Session-Token',token]])assert.equal(gate(req(base,{rawHeaders})),false)},
 methods(){const gate=make();for(const method of ['POST','HEAD','PUT','DELETE','OPTIONS','CONNECT'])assert.equal(gate(req(base,{method})),false);for(const kv of [['Content-Length','0'],['Transfer-Encoding','chunked'],['Upgrade','websocket'],['Expect','100-continue'],['X-Cumora-Dev-Mode','1']])assert.equal(gate(req(base,{rawHeaders:[...headers,...kv]})),false)},
 scope(){const gate=make();config.room='other';assert.equal(gate(req(base)),true);assert.equal(gate(req('/api/conversations/other/messages?limit=100')),false);clock=1050;assert.equal(gate(req('/api/auth/me')),false)},
 invalid(){for(const x of [{room:'../other'},{workspace:'a/b'},{memberPin:token},{until:999},{until:2000},{url:'http://localhost/untrusted'}])assert.throws(()=>makeMemberGate({...config,...x},()=>clock))}
};cases[process.argv[2]]()
