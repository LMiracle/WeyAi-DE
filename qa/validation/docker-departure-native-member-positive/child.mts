// Runs as a separate OS process. Only the native reader DB credentials enter this process.
import {createInterface} from 'node:readline'
import {channel} from 'node:diagnostics_channel'
const lines=createInterface({input:process.stdin,crlfDelay:Infinity})[Symbol.asyncIterator]()
const emit=(o:object)=>process.stdout.write(JSON.stringify(o)+'\n')
try {
  const config=JSON.parse((await lines.next()).value)
  const {env}=await import('./server/src/env.js');env.DATABASE_URL=config.db
  const {pool}=await import('./server/src/db/pool.js')
  const {rows:[who]}=await pool.query("SELECT session_user AS login, has_table_privilege(session_user,'public.messages','UPDATE') AS writes,has_table_privilege(session_user,'public.sessions','DELETE') AS deletes")
  if(who.login!=='qa_native_member'||who.writes||who.deletes)throw Error('login')
  const audit:{route:string,status:number}[]=[];const first=`/api/conversations/${config.enrollment.room}/messages?limit=100`
  channel('http.server.response.finish').subscribe(({request:r,response:s}:any)=>{
    audit.push({route:r.method!=='GET'?'other':(r.originalUrl??r.url)==='/api/auth/me'?'principal':(r.originalUrl??r.url)===first?'history':(r.originalUrl??r.url)===first+'&before=2'?'history_before_2':'other',status:s.statusCode})
  })
  const {mountNativeMember}=await import('./mount-native.mts')
  const app=await mountNativeMember('/bridge/member',config.enrollment);emit({ready:true})
  const msg=await lines.next();if(msg.done||msg.value!=='finish')throw Error('finish')
  await app.close();await pool.end();emit({closed:true,audit,counts:app.counts()});process.exitCode=0
} catch(e){emit({failed: typeof e?.code==='string'&&/^[A-Z0-9_]{1,32}$/.test(e.code)?e.code:'native_child'});process.exitCode=1}
process.exit(process.exitCode??1)
