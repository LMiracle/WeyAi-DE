// Executed inside the throwaway IM container. Credentials arrive on stdin only.
const {readFileSync}=require('node:fs'),assert=require('node:assert/strict')
const {actors,phase,rounds,soak}=JSON.parse(readFileSync(0,'utf8'))
const wait=ms=>new Promise(r=>setTimeout(r,ms))
async function call(actor,op,extra={},want=200){
 const resp=await fetch('http://127.0.0.1:8080/member/'+op,{method:'POST',signal:AbortSignal.timeout(15000),headers:{'content-type':'application/json','Authorization':'Bearer '+actor.token},body:JSON.stringify({employee:actor.id,...extra})})
 if(resp.status!==want)throw Error(`${op} HTTP ${resp.status} want ${want}`)
 if(want===200)return resp.json()
}
async function history(a){return (await call(a,'history')).rows}
async function verify(a,expected,offline){
 const rows=await history(a),questions=rows.filter(r=>r.author===a.owner),answers=rows.filter(r=>r.author===a.id)
 assert.equal(rows.length,questions.length+answers.length,'unexpected sender')
 assert.equal(questions.length,expected,'missing input')
 assert.equal(new Set(questions.map(r=>r.id)).size,expected)
 assert.equal(new Set(questions.map(r=>r.body)).size,expected)
 const quotes=new Map()
 for(const reply of answers){assert(!quotes.has(reply.quote),'duplicate reply');quotes.set(reply.quote,reply.body)}
 for(const question of questions){
  assert(question.body.startsWith('NODE-PROBE '+a.marker+'-'),'crossed input')
  const reply=quotes.get(question.id)
  if(reply!==undefined){
   if(question.body.endsWith('-interrupt0'))assert.match(reply,/处理期间服务中断/)
   else assert.equal(reply,question.body.replace('NODE-PROBE ','NODE-VERIFIED '),'wrong marker')
  }
  else if(!offline)return false
 }
 assert.equal(answers.length,expected-Number(offline),'wrong reply count')
 return true
}
async function main(){
 const samples=[],origins=actors.map(()=>[])
 if(phase==='start')await Promise.all(actors.map((a,i)=>call(a,'history',{employee:actors[(i+1)%actors.length].id},404)))
 for(let j=0;j<rounds;j++){
  const times=await Promise.all(actors.map(async(a,i)=>{
   const t=performance.now();const id=phase==='recover'?a.last:(await call(a,'send',{text:`NODE-PROBE ${a.marker}-${phase==='interrupt'&&i!==0?'live':phase}${j}`})).id
   assert(id);a.last=id;origins[i].push(id)
   if((phase==='down'||phase==='interrupt')&&i===0)return null
   while(performance.now()-t<50000){const rows=await history(a);if(rows.some(r=>r.quote===id&&r.author===a.id))return Math.round(performance.now()-t);await wait(350)}
   throw Error(`reply timeout actor ${i} phase ${phase} round ${j}`)
  }))
  samples.push(...times.filter(x=>x!==null))
 }
 if(phase==='final')await wait(2200)
 if(soak)await Promise.all(actors.map(async(a,i)=>{
  const rows=await history(a)
  for(const id of origins[i]){
   const input=rows.filter(x=>x.id===id&&x.author===a.owner),out=rows.filter(x=>x.quote===id)
   assert.equal(input.length,1);assert.equal(out.length,1);assert.equal(out[0].author,a.id)
   assert.equal(out[0].body,input[0].body.replace('NODE-PROBE ','NODE-VERIFIED '))
  }
 }))
 else await Promise.all(actors.map(async(a,i)=>assert(await verify(a,a.count+(phase==='recover'?0:rounds),(phase==='down'||phase==='interrupt')&&i===0),'missing reply')))
 console.log(JSON.stringify({samples,origins,last:actors.map(a=>a.last)}))
}
main().catch(e=>{console.error('FAIL',e.message.slice(0,100));process.exitCode=1})
