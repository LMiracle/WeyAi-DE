const assert=require('node:assert/strict'),crypto=require('node:crypto'),fs=require('node:fs'),path=require('node:path')
const {verifyProfile,save,load,probe}=require('../../../de-im/client/origin.cjs')
const {privateKey,publicKey}=crypto.generateKeyPairSync('ed25519')
const profile=(origin,expires=Date.now()+3600000)=>{const body=JSON.stringify({version:1,name:'测试企业',origin,expires});return JSON.stringify({body,signature:crypto.sign(null,Buffer.from(body),privateKey).toString('base64')})}
const raw=profile('https://a.example.org:4433')
assert.equal(verifyProfile(raw,publicKey).name,'测试企业')
for(const bad of [raw.replace('a.example','b.example'),profile('https://a.example',1),profile('http://example.org'),profile('https://u:p@example.org'),profile('https://example.org/other'),profile('https://x.cumora.ai'),profile('https://example.org?hello'),profile('https://example.org#frag'),profile('https://example.org:0')])assert.throws(()=>verifyProfile(bad,publicKey))
const dir=fs.mkdtempSync(path.resolve('dist/beta2/profile-'));try{save(dir,raw,publicKey);assert.equal(load(dir,publicKey).origin,'https://a.example.org:4433');assert.throws(()=>save(dir,'{}',publicKey));assert.equal(load(dir,publicKey).name,'测试企业')}finally{fs.rmSync(dir,{recursive:true})}
;(async()=>{let requests=0;await probe('https://a.example.org',async(url,opts)=>{assert.equal(opts.redirect,'error');assert(!opts.headers);requests++;return Response.json({ok:true})});assert.equal(requests,1);await assert.rejects(probe('https://a.example.org',async()=>Response.json({ok:false})));console.log('PASS origin signature, expiry, persistence, URL policy, no credential probe')})()
