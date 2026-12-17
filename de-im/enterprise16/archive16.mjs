// Local operator only. No HTTP restore endpoint or writes to the live stream.
import pg from 'pg'
import fs from 'node:fs'
import {createHash} from 'node:crypto'
const [op,t]=process.argv.slice(2)
function check(ok){if(!ok)throw Error('INVALID_ARCHIVE')}
check(/^[0-9a-f]{32}$/.test(t))
const db=new pg.Client({host:'/run/im',user:'im',database:'im_test'})
await db.connect()
try{
  await db.query('BEGIN ISOLATION LEVEL REPEATABLE READ')
  const group='g-'+createHash('sha256').update(JSON.stringify([t,''])).digest('hex').slice(0,32)
  const rooms=(await db.query(`SELECT DISTINCT cm.conversation_id AS id, p.uid FROM conversation_members cm
    JOIN de16_people p ON p.tenant=cm.company_id AND p.uid=cm.participant_id AND p.active
    WHERE cm.company_id=$1 AND (cm.conversation_id=$2 OR EXISTS(SELECT 1 FROM de16_agents a WHERE a.tenant=$1 AND a.direct=cm.conversation_id AND a.owner=p.member))`,[t,group])).rows
  check(rooms.length)
  const version='im16-history-1'
  if(op==='pack'){
    const history=[];let size=0
    for(const id of new Set(rooms.map(r=>r.id))){
      const rows=(await db.query(`SELECT m.id,COALESCE(p.member,m.author_id) AS author,m.body,m.quoted_message_id AS quote,m.attachments
        FROM messages m LEFT JOIN de16_people p ON p.tenant=m.company_id AND p.uid=m.author_id
        WHERE m.company_id=$1 AND m.conversation_id=$2 AND m.kind='text' AND m.delivery_recipient_id IS NULL AND m.tool IS NULL AND m.poll IS NULL ORDER BY m.sequence LIMIT 10001`,[t,id])).rows
      check(rows.length<=10000)
      for(const row of rows){
        row.files=[]
        for(const f of row.attachments??[]){
          check(/^attachments\/[a-f0-9]{32}\.[a-z0-9]{1,12}$/.test(f.key)&&f.url==='/uploads/'+f.key&&f.size>0&&f.size<=2097152)
          const path='/state/app/uploads/'+f.key
          check(fs.lstatSync(path).isFile() && fs.realpathSync(path)===path)
          const bytes=fs.readFileSync(path);check(bytes.length===f.size)
          row.files.push({name:f.name,data:bytes.toString('base64')})
        }
        delete row.attachments;size+=Buffer.byteLength(JSON.stringify(row));check(size<=64*1024*1024)
      }
      history.push({id,readers:rooms.filter(r=>r.id===id).map(r=>r.uid),rows})
    }
    await db.query('COMMIT');process.stdout.write(JSON.stringify({version,tenant:t,history}))
  }else{
    check(op==='restore');const chunks=[];for await(const chunk of process.stdin)chunks.push(chunk)
    const doc=JSON.parse(Buffer.concat(chunks));check(doc.version===version&&doc.tenant===t&&doc.history.length)
    await db.query('DELETE FROM de16_archive WHERE tenant=$1',[t])
    for(const room of doc.history){
      check(rooms.some(r=>r.id===room.id)&&Array.isArray(room.readers)&&Array.isArray(room.rows))
      await db.query('INSERT INTO de16_archive(tenant,room,readers,entries) VALUES($1,$2,$3,$4)',[t,room.id,room.readers,JSON.stringify(room.rows)])
    }
    await db.query('COMMIT');console.log('restored')
  }
}finally{await db.end()}
