// Private DE gateway listener. Do not mount the general Cumora router here.
import express from 'express'
import {initUploads,receive,publish} from './chunks.mjs'
import {decodeUpload,readAttachment} from './attachments.mjs'
import {createServer} from 'node:http'
import {once} from 'node:events'
import {createHmac,randomBytes,timingSafeEqual} from 'node:crypto'
import {WebSocketServer} from 'ws'
import {sub,CH_MESSAGE_NEW} from './server/src/redis.js'
import {resolveWsEventRecipientUserIds} from './server/src/ws.js'

export async function startMemberApi({runtime,scopes,ssoKey,query,one,human,group,serialize,need,readonly}){
  await initUploads()
  const app=express(),server=createServer(app)
  // Explicit allowlist: existing unrelated Cumora groups stay inaccessible.
  await query(`CREATE TABLE IF NOT EXISTS de_human_groups(
    tenant text NOT NULL, room text NOT NULL, creator text NOT NULL,
    PRIMARY KEY(tenant,room),FOREIGN KEY(tenant,creator) REFERENCES de16_people(tenant,member))`)
  async function seats(p,room,ids,invite){
    if(!invite){
      await query('DELETE FROM de_group_seats WHERE company_id=$1 AND conversation_id=$2 AND employee=ANY($3::text[])',[p.tenant,room,ids]);return
    }
    await query(`INSERT INTO de_group_seats(company_id,conversation_id,employee,joined_after)
      SELECT a.tenant,$2,a.employee,COALESCE((SELECT max(sequence) FROM messages WHERE company_id=$1 AND conversation_id=$2),0)
      FROM de16_agents a JOIN conversation_members m ON m.company_id=a.tenant AND m.participant_id=a.employee AND m.conversation_id=$2
      WHERE a.tenant=$1 AND NOT a.retired AND a.owner=$4 AND a.employee=ANY($3::text[]) ON CONFLICT DO NOTHING`,[p.tenant,room,ids,p.member])
  }
  const tickets=new Map(),clients=new Map(),instanceId=randomBytes(16).toString('hex')
  await query(`CREATE TABLE IF NOT EXISTS de_human_directs(
    tenant text NOT NULL,room text NOT NULL,first_uid text NOT NULL,second_uid text NOT NULL,
    PRIMARY KEY(tenant,room),UNIQUE(tenant,first_uid,second_uid),CHECK(first_uid<>second_uid))`)
  // Check both current participants even for old history and delayed WS fanout.
  const directAccess=(tenant,room,uid)=>`EXISTS (SELECT 1 FROM de_human_directs hd
    JOIN de16_people f ON f.tenant=hd.tenant AND f.uid=hd.first_uid AND f.active
    JOIN de16_people s ON s.tenant=hd.tenant AND s.uid=hd.second_uid AND s.active
    WHERE hd.tenant=${tenant} AND hd.room=${room} AND ${uid} IN (hd.first_uid,hd.second_uid)
    AND (SELECT count(*)=2 AND bool_and(cm2.participant_id IN (hd.first_uid,hd.second_uid))
      FROM conversation_members cm2 WHERE cm2.company_id=hd.tenant AND cm2.conversation_id=hd.room))`
  const live=`FROM de16_people d JOIN company_members cm ON cm.company_id=d.tenant AND cm.user_id=d.uid
    JOIN users u ON u.id=d.uid AND u.deleted_at IS NULL
    JOIN participants p ON p.company_id=d.tenant AND p.id=d.uid AND p.kind='human' AND p.departed_at IS NULL
    JOIN companies c ON c.id=d.tenant WHERE d.active AND d.weysub IS NOT NULL AND d.weyrev IS NOT NULL`
  async function authenticate(header){
    const match=header?.match(/^Bearer ([a-f0-9]{64})\.([^\s.]{1,128})\.(\d{10})\.([a-f0-9]{64})$/)
    need(match&&Math.abs(Date.now()/1000-Number(match[3]))<30,401)
    const [,subject,revision,ts,mac]=match
    const sig=createHmac('sha256',ssoKey).update(`${subject}.${revision}.${ts}.api`).digest()
    need(timingSafeEqual(sig,Buffer.from(mac,'hex')),401)
    const p=await one(`SELECT d.uid,d.tenant,d.member,d.name,d.department,d.weysub,d.weyrev,c.name AS company,c.slug ${live}
      AND d.weysub=$1 AND d.weyrev=$2`,[subject,revision])
    need(p,401);return p
  }
  // Both the projected owner and actual room membership are necessary.
  async function rooms(p){
    const {rows}=await query(`SELECT c.id,a.retired,dm.employee AS service,(c.kind='group' AND dm.room IS NULL AND c.id<>$4) AS can_invite,EXISTS(SELECT 1 FROM de_human_groups h
      JOIN de16_people creator ON creator.tenant=h.tenant AND creator.member=h.creator
      WHERE h.tenant=c.company_id AND h.room=c.id AND creator.uid=$2) AS manager FROM conversations c
      JOIN conversation_members m ON m.company_id=c.company_id AND m.conversation_id=c.id AND m.participant_id=$2
      LEFT JOIN de16_agents a ON a.tenant=c.company_id AND a.direct=c.id AND a.owner=$3
      LEFT JOIN de_service_dm dm ON dm.tenant=c.company_id AND dm.room=c.id AND dm.uid=$2
      WHERE c.company_id=$1 AND ((dm.room IS NOT NULL AND de_serves($1,dm.employee,$2,NULL)) OR (c.kind='group' AND (c.id=$4 OR EXISTS (SELECT 1 FROM de_human_groups h WHERE h.tenant=c.company_id AND h.room=c.id))) OR (c.kind='direct' AND ((a.employee IS NOT NULL AND (a.retired OR de_serves($1,a.employee,$2,NULL))) OR ${directAccess('c.company_id','c.id','$2')})))`,
      [p.tenant,p.uid,p.member,group(p.tenant)])
    return new Map(rows.map(x=>[x.id,x]))
  }
  // Directory visibility is tenant-wide. Invitation remains owner-only; DM access is checked separately.
  async function contacts(p,directory=true){
    return (await query(`SELECT x.id,x.name,x.kind,x.role,x.initial,x.avatar_bg AS "avatarBg",x.status,d.department,
      CASE WHEN a.employee IS NULL THEN NULL WHEN a.retired THEN 'retired'
        WHEN presence.seen>now()-interval '60 seconds' THEN presence.state ELSE 'unknown' END AS "runtimeState",x.departed_at AS "departedAt",
      CASE WHEN a.employee IS NULL THEN NULL WHEN a.retired THEN 'none'
        WHEN de_serves($1,a.employee,$3,NULL) THEN 'direct'
        WHEN EXISTS (SELECT 1 FROM conversation_members viewer
          JOIN conversation_members agent ON agent.company_id=viewer.company_id AND agent.conversation_id=viewer.conversation_id AND agent.participant_id=x.id
          JOIN conversations room ON room.company_id=viewer.company_id AND room.id=viewer.conversation_id AND room.kind='group'
          WHERE viewer.company_id=x.company_id AND viewer.participant_id=$3 AND (room.id=$5 OR EXISTS (
            SELECT 1 FROM de_human_groups h WHERE h.tenant=room.company_id AND h.room=room.id))
          AND de_serves($1,a.employee,$3,room.id)) THEN 'group' ELSE 'none' END AS "serviceAccess",
      NULL AS bio,NULL AS tools FROM participants x
      LEFT JOIN de16_people d ON d.tenant=x.company_id AND d.uid=x.id AND d.active
      LEFT JOIN de16_agents a ON a.tenant=x.company_id AND a.employee=x.id AND a.direct IS NOT NULL
        AND (a.owner=$2 OR ($4::boolean AND NOT a.retired))
      LEFT JOIN de_employee_presence presence ON presence.tenant=a.tenant AND presence.employee=a.employee
      WHERE x.company_id=$1 AND ((x.departed_at IS NULL AND (d.uid IS NOT NULL OR (a.employee IS NOT NULL AND NOT a.retired))) OR
        (a.retired AND a.owner=$2 AND EXISTS(SELECT 1 FROM conversation_members cm WHERE cm.company_id=a.tenant AND cm.conversation_id=a.direct AND cm.participant_id=$3))) ORDER BY x.id`,[p.tenant,p.member,p.uid,directory,group(p.tenant)])).rows
  }
  async function route(req){
    const p=await authenticate(req.headers.authorization)
    need(req.headers['x-company-id']===undefined||req.headers['x-company-id']===p.tenant,403)
    const key=req.method+' '+req.url,b=req.body??{}
    if(key==='GET /api/auth/me')return {
      user:{id:p.uid,name:p.name,email:'',emailVerified:false,providers:[],department:p.department},
      activeCompanyId:p.tenant,companies:[{id:p.tenant,name:p.company,slug:p.slug,role:'member'}],
      serverCapabilities:{invitationEmail:false},readonly}
    if(key==='POST /api/auth/ws-ticket'){
      need(!Object.keys(b).length);need(tickets.size<4096,429)
      const ticket=randomBytes(32).toString('hex')
      tickets.set(ticket,{p,expires:Date.now()+15000});return {ticket}
    }
    if(key==='GET /api/participants')return contacts(p)
    if(key.startsWith('GET /api/search?')){
      const params=new URLSearchParams(req.url.slice(req.url.indexOf('?')+1))
      const q=params.get('q')?.trim()
      need(params.size===1&&q&&q.length<=200)
      const allowed=await rooms(p),visible=new Set((await contacts(p)).map(x=>x.id))
      const result=await human(p.tenant,p.uid,'search?q='+encodeURIComponent(q))
      const safe=rows=>rows.filter(x=>allowed.has(x.id)).map(x=>({...x,members:x.members.filter(id=>visible.has(id))}))
      // Don't expose company-wide directory hits or unapproved direct creation.
      return {participants:[],rooms:safe(result.rooms),groups:safe(result.groups),
        messages:result.messages.filter(m=>allowed.has(m.conversationId))}
    }
    const upload=key.match(/^POST \/api\/conversations\/([\w.-]{1,128})\/uploads(?:\/([a-f0-9]{32}))?$/)
    if(upload){
      const access=(await rooms(p)).get(upload[1]);need(access,404);need(!readonly&&!access.retired&&!access.service,403)
      return receive(p,upload[1],upload[2],b)
    }
    const fileRoute=key.match(/^GET \/api\/conversations\/([\w.-]{1,128})\/messages\/(m-[\w-]{1,126})\/files\/(0|[1-9]|1[0-5])(?:\?offset=(\d+))?$/)
    if(fileRoute){
      const [,room,mid,slot]=fileRoute
      need((await rooms(p)).has(room),404)
      const record=await one(`SELECT COALESCE(m.attachments -> $4::int,
        CASE WHEN $4::int=0 THEN m.attachment END) AS item
        FROM messages m JOIN conversation_members cm ON cm.company_id=m.company_id
        AND cm.conversation_id=m.conversation_id AND cm.participant_id=$3
        WHERE m.company_id=$1 AND m.conversation_id=$2 AND m.id=$5
        AND (m.delivery_recipient_id IS NULL OR m.delivery_recipient_id=$3 OR m.author_id=$3)`,[p.tenant,room,p.uid,Number(slot),mid])
      const f=record?.item
      const bytes=await readAttachment(f,fileRoute[4]===undefined?undefined:Number(fileRoute[4]))
      return {name:f.name,data:bytes.toString('base64')}
    }
    const membership=key.match(/^POST \/api\/conversations\/([\w.-]{1,128})\/members$/)
    if(membership){
      const room=membership[1]
      need(!readonly&&room!==group(p.tenant),403)
      const access=(await rooms(p)).get(room)
      need(access,404);need(access.can_invite&&(b.action==='invite'||access.manager),403)
      need(Object.keys(b).sort().join(',')==='action,id'&&['invite','remove'].includes(b.action)&&typeof b.id==='string')
      const people=new Set((await contacts(p,false)).filter(x=>!x.departedAt).map(x=>x.id))
      need(b.id!==p.uid&&people.has(b.id),403)
      const roster=async()=> (await query(`SELECT participant_id FROM conversation_members
        WHERE company_id=$1 AND conversation_id=$2 ORDER BY ordinal`,[p.tenant,room])).rows.map(x=>x.participant_id)
      const before=await roster(),invite=b.action==='invite'
      const changed=before.includes(b.id)!==invite
      if(changed){
        const {addConversationMember,removeConversationMember}=await import('./server/src/agents/membership.js')
        const args={companyId:p.tenant,conversationId:room,actorId:p.uid,memberId:b.id}
        const result=invite?await addConversationMember(args):await removeConversationMember({...args,kind:'kicked'})
        need(result,409)
      }
      const members=await roster();need(members.includes(b.id)===invite,409)
      await seats(p,room,[b.id],invite)
      if(changed)for(const [ws,other] of clients){
        if(other.tenant!==p.tenant||ws.readyState!==ws.OPEN)continue
        const removed=!invite&&other.uid===b.id
        if(!removed&&!members.includes(other.uid))continue
        try{ws.send(JSON.stringify(removed?{type:'de.removed',conversationId:room}:{type:'de.rooms'}))}catch{ws.terminate()}
      }
      return {changed,members:members.filter(id=>people.has(id))}
    }
    if(key==='POST /api/conversations/direct'){
      need(!readonly,403)
      need(Object.keys(b).join(',')==='otherId'&&typeof b.otherId==='string'&&/^[\w.-]{1,80}$/.test(b.otherId))
      need(b.otherId!==p.uid&&await one(`SELECT 1 FROM de16_people d JOIN participants x ON x.company_id=d.tenant AND x.id=d.uid
        WHERE d.tenant=$1 AND d.uid=$2 AND d.active AND x.kind='human' AND x.departed_at IS NULL`,[p.tenant,b.otherId]),403)
      const pair=[p.uid,b.otherId].sort()
      const {id}=await human(p.tenant,p.uid,'conversations/direct',{otherId:b.otherId})
      need(typeof id==='string',502)
      const registered=await query(`INSERT INTO de_human_directs(tenant,room,first_uid,second_uid)
        SELECT $1,$2,$3,$4 FROM conversations c WHERE c.company_id=$1 AND c.id=$2 AND c.kind='direct'
        AND (SELECT count(*)=2 AND bool_and(m.participant_id IN ($3,$4)) FROM conversation_members m WHERE m.company_id=c.company_id AND m.conversation_id=c.id)
        ON CONFLICT DO NOTHING`,[p.tenant,id,...pair])
      need((await rooms(p)).has(id),409)
      if(registered.rowCount)for(const [ws,other] of clients){
        if(other.tenant===p.tenant&&pair.includes(other.uid)&&ws.readyState===ws.OPEN){
          try{ws.send(JSON.stringify({type:'de.rooms'}))}catch{ws.terminate()}
        }
      }
      return {id}
    }
    if(key==='POST /api/conversations'){
      need(!readonly,403)
      need(Object.keys(b).every(k=>['title','members'].includes(k)))
      need(typeof b.title==='string'&&b.title.trim()&&b.title.trim().length<=80)
      need(Array.isArray(b.members)&&b.members.length>=1&&
        new Set(b.members).size===b.members.length&&!b.members.includes(p.uid)&&
        b.members.every(id=>typeof id==='string'&&/^[\w.-]{1,80}$/.test(id)))
      const people=new Set((await contacts(p,false)).filter(x=>!x.departedAt).map(x=>x.id))
      need(b.members.every(id=>people.has(id)),403)
      const created=await human(p.tenant,p.uid,'conversations',{title:b.title.trim(),members:b.members,deHumanGroup:true})
      need(created?.id&&created.members?.length===b.members.length+1,502)
      need((await rooms(p)).has(created.id),502)
      await seats(p,created.id,b.members,true)
      for(const [ws,other] of clients){
        if(other.tenant===p.tenant && created.members.includes(other.uid) && ws.readyState===ws.OPEN){
          try{ws.send(JSON.stringify({type:'de.rooms'}))}catch{ws.terminate()}
        }
      }
      return created
    }
    if(key==='GET /api/conversations'){
      await scopes.ensureRooms(p)
      const allowed=await rooms(p),agents=await contacts(p),visible=new Set(agents.map(x=>x.id))
      const agentNames=new Map(agents.map(x=>[x.id,x.name]))
      const rows=await human(p.tenant,p.uid,'conversations')
      const archived=[...allowed.values()].filter(x=>x.retired).map(x=>x.id)
      if(archived.length){
        const retired=await query(`SELECT c.id,c.kind,c.members,x.name AS title,c.updated_at AS "updatedAt",0 AS "unreadCount"
          FROM de16_agents a JOIN conversations c ON c.company_id=a.tenant AND c.id=a.direct
          JOIN participants x ON x.company_id=a.tenant AND x.id=a.employee
          WHERE a.tenant=$1 AND a.owner=$2 AND a.retired AND c.id=ANY($3::text[])`,[p.tenant,p.member,archived])
        for(const item of retired.rows)if(!rows.some(x=>x.id===item.id))rows.push(item)
      }
      return rows.filter(x=>allowed.has(x.id)).map(x=>({...x,...(allowed.get(x.id).service?{kind:'direct',title:agentNames.get(allowed.get(x.id).service)}:{}),retired:!!allowed.get(x.id).retired,canInviteMembers:!readonly&&!!allowed.get(x.id).can_invite,canManageMembers:!readonly&&allowed.get(x.id).manager,members:x.members.filter(id=>visible.has(id)),readonly:readonly||!!allowed.get(x.id).retired}))
    }
    const match=key.match(/^(GET|POST) \/api\/conversations\/([\w-][\w.-]{0,127})\/(messages|read)(?:\?([^#]+))?$/)
    need(match,404)
    const [,method,room,action,search]=match,path=`conversations/${room}/${action}`
    const access=(await rooms(p)).get(room);need(access,404)
    if(method==='GET'){
      need(action==='messages',404)
      const params=new URLSearchParams(search)
      for(const [k,v] of params)need(['before','limit'].includes(k)&&params.getAll(k).length===1&&/^\d{1,10}$/.test(v)&&Number(v)<=2147483647)
      const rows=await human(p.tenant,p.uid,path+(search?'?'+params:''))
      need(rows.every(x=>x.conversationId===room),502)
      const ids=rows.filter(x=>x.authorId===p.uid).map(x=>x.id)
      if(ids.length){
        const statuses=await query(`SELECT origin,CASE WHEN state='running' AND updated_at<now()-interval '10 minutes'
          THEN 'unknown' ELSE state END AS state FROM de_work_state WHERE tenant=$1 AND room=$2 AND origin=ANY($3::text[])`,[p.tenant,room,ids])
        const byId=new Map(statuses.rows.map(x=>[x.origin,x.state]))
        for(const item of rows)if(byId.has(item.id))item.workState=byId.get(item.id)
      }
      return rows
    }
    need(!search,404);need(!readonly&&!access.retired,403)
    if(access.service)need(!b.attachments&&!b.file&&!b.share&&!b.handoff,403)
    if(action==='read'){
      need(!Object.keys(b).length)
      const result=await human(p.tenant,p.uid,path,{})
      // Invalidate only this identity's badges after the native DB commit.
      const frame=JSON.stringify({type:'de.read',conversationId:room})
      for(const [ws,client] of clients){
        if(ws.readyState!==ws.OPEN||client.tenant!==p.tenant||client.uid!==p.uid||
           client.weysub!==p.weysub||client.weyrev!==p.weyrev)continue
        try{ws.send(frame)}catch{ws.terminate()}
      }
      return result
    }
    need(Object.keys(b).every(k=>['body','clientId','quotedMessageId','file','share'].includes(k)))
    need(typeof b.body==='string'&&(b.body.trim()||b.file)&&Buffer.byteLength(b.body)<=4000)
    need(typeof b.clientId==='string'&&/^[\w.-]{1,80}$/.test(b.clientId))
    if(b.quotedMessageId!=null){
      need(typeof b.quotedMessageId==='string'&&b.quotedMessageId.length<=128)
      need(await one('SELECT 1 FROM messages WHERE company_id=$1 AND conversation_id=$2 AND id=$3',[p.tenant,room,b.quotedMessageId]),404)
    }
    if('share' in b){
      const source=b.share
      need(!('file' in b)&&!('quotedMessageId' in b)&&source&&Object.keys(source).sort().join(',')==='index,mid,room')
      need(typeof source.room==='string'&&typeof source.mid==='string'&&source.index===0)
      need(source.room!==room&&room!==group(p.tenant),403)
      need((await rooms(p)).has(source.room),404)
      // Resolve the actual employee-authored reply. Never accept a storage URL from the renderer.
      const row=await one(`SELECT m.attachments->0 AS item FROM messages m
        JOIN de16_agents src ON src.tenant=m.company_id AND src.direct=m.conversation_id AND src.employee=m.author_id
        JOIN de16_agents dst ON dst.tenant=src.tenant AND dst.direct=$5 AND dst.owner=src.owner
        WHERE src.tenant=$1 AND src.owner=$2 AND src.direct=$3 AND m.id=$4 AND m.quoted_message_id IS NOT NULL
        AND (m.delivery_recipient_id IS NULL OR m.delivery_recipient_id=$6)
        AND NOT src.retired AND NOT dst.retired`,[p.tenant,p.member,source.room,source.mid,room,p.uid])
      const f=row?.item
      need(f&&typeof f.key==='string'&&/^attachments\/[a-f0-9]{32}\.(txt|md)$/.test(f.key)&&f.url==='/uploads/'+f.key&&f.size>0&&f.size<=65536,404)
      b.file={name:f.name,dataBase64:(await readAttachment(f)).toString('base64')}
    }
    if('file' in b){
      const f=b.file
      const chunked=f&&typeof f.uploadId==='string'
      if(chunked)need(/^[a-f0-9]{32}$/.test(f.uploadId)&&Object.keys(f).sort().join(',')==='name,uploadId')
      // Serialized against sync and other member writes. Retry before creating a second blob.
      const prev=await one(`SELECT id,sequence,body,quoted_message_id,attachments->0 AS file FROM messages
        WHERE company_id=$1 AND conversation_id=$2 AND author_id=$3 AND client_id=$4`,[p.tenant,room,p.uid,b.clientId])
      if(chunked){
        if(prev){
          need(prev.body===b.body&&prev.quoted_message_id===(b.quotedMessageId??null)&&prev.file?.name===f.name&&prev.file.key==='attachments/'+f.uploadId+'.bin',409)
          return {id:prev.id,sequence:prev.sequence}
        }
        return publish(p,room,f,b.clientId,attachment=>human(p.tenant,p.uid,path,{body:b.body,clientId:b.clientId,quotedMessageId:b.quotedMessageId,attachments:[attachment]}))
      }
      const {bytes,mime}=decodeUpload(f)
      if(prev){
        const saved=prev.file
        need(prev.body===b.body&&prev.quoted_message_id===(b.quotedMessageId??null)&&saved?.name===f.name&&
          saved.size===bytes.length&&/^attachments\/[a-f0-9]{32}\.[a-z0-9]{1,12}$/.test(saved.key),409)
        need(saved.mime===mime&&(await readAttachment(saved)).equals(bytes),409)
        return {id:prev.id,sequence:prev.sequence}
      }

      const attachment=await human(p.tenant,p.uid,'uploads',{...f,mime})
      return human(p.tenant,p.uid,path,{body:b.body,clientId:b.clientId,quotedMessageId:b.quotedMessageId,attachments:[attachment]})
    }
    return human(p.tenant,p.uid,path,b)
  }
  app.disable('x-powered-by')
  app.use((req,res,next)=>{res.set({'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'});next()})
  app.post(/^\/api\/conversations\/[\w.-]+\/(?:messages|uploads(?:\/[a-f0-9]{32})?)$/,async(req,res,next)=>{
    try{await authenticate(req.headers.authorization);next()}catch(e){next(e)}
  },express.json({limit:'7mb',inflate:false}))
  app.use(express.json({limit:'24kb',inflate:false}))
  app.use(async(req,res,next)=>{
    try{await serialize(async()=>{res.json(await route(req))})}catch(e){next(e)}
  })
  app.use((e,req,res,next)=>{
    const status=e.http??([400,413,415].includes(e.status)?e.status:503)
    res.status(status).json({error:({401:'UNAUTHORIZED',403:'FORBIDDEN',404:'NOT_FOUND'})[status]??(status>=500?'UNAVAILABLE':'INVALID_REQUEST')})
  })

  const wss=new WebSocketServer({noServer:true,maxPayload:1024})
  const current=p=>one(`SELECT 1 ${live} AND d.uid=$1 AND d.tenant=$2 AND d.weysub=$3 AND d.weyrev=$4`,[p.uid,p.tenant,p.weysub,p.weyrev])
  server.on('upgrade',(req,socket,head)=>{
    socket.on('error',()=>socket.destroy())
    const t=req.url.match(/^\/ws\?t=([a-f0-9]{64})$/)?.[1],item=tickets.get(t)
    const reject=()=>socket.end('HTTP/1.1 401 Unauthorized\r\nConnection: close\r\n\r\n')
    if(!item||item.claimed)return reject()
    item.claimed=true
    serialize(async()=>{
      if(!tickets.delete(t)||!await current(item.p)||item.expires<=Date.now())return reject()
      wss.handleUpgrade(req,socket,head,ws=>{
        clients.set(ws,item.p)
        ws.on('error',()=>ws.terminate());ws.on('close',()=>clients.delete(ws))
        ws.on('message',()=>ws.close(1008,'receive only'))
        ws.on('pong',()=>{ws.alive=true});ws.alive=true
        ws.send(JSON.stringify({type:'hello',instanceId,ts:Date.now()}))
      })
    }).catch(()=>socket.destroy())
  })
  // Re-check idle connections as well as every event. Never use cached company
  // membership as permission to receive a direct message.
  let checking=false,tick=0
  setInterval(()=>{
    for(const [t,item] of tickets)if(item.expires<=Date.now())tickets.delete(t)
    if(checking||!clients.size)return
    checking=true
    serialize(async()=>{
      const ping=++tick%30===0
      const active=(await query(`SELECT d.uid,d.tenant,d.weysub,d.weyrev ${live} AND d.uid=ANY($1::text[])`,[[...clients.values()].map(p=>p.uid)])).rows
      const byId=new Map(active.map(p=>[p.uid,p]))
      for(const [ws,p] of clients){
        const row=byId.get(p.uid)
        if(row?.tenant!==p.tenant||row.weysub!==p.weysub||row.weyrev!==p.weyrev)ws.close(4401,'revoked')
        else if(ping&&ws.readyState===ws.OPEN){if(!ws.alive)ws.terminate();else{ws.alive=false;ws.ping()}}
      }
    }).catch(()=>{for(const ws of clients.keys())ws.terminate()}).finally(()=>{checking=false})
  },1000).unref()
  runtime.on('de-work',({tenant,employee,room,origin,state})=>{
    serialize(async()=>{
      const row=await one(`SELECT d.uid,d.weysub,d.weyrev ${live}
        AND d.tenant=$1 AND EXISTS (SELECT 1 FROM de16_agents a
          JOIN conversation_members member ON member.company_id=a.tenant AND member.conversation_id=a.direct
          WHERE a.tenant=d.tenant AND a.owner=d.member AND member.participant_id=d.uid
            AND a.employee=$2 AND a.direct=$3 AND NOT a.retired)`,[tenant,employee,room])
      if(!row)return
      const frame=JSON.stringify({type:'de.work',conversationId:room,origin,state})
      for(const [ws,p] of clients)if(p.tenant===tenant&&row.uid===p.uid&&p.weysub===row.weysub&&p.weyrev===row.weyrev&&ws.readyState===ws.OPEN){
        try{ws.send(frame)}catch{ws.terminate()}
      }
    }).catch(()=>console.warn('WORK_EVENT_UNAVAILABLE'))
  })
  let pendingBytes=0
  sub.on('message',(channel,payload)=>{
    if(channel!==CH_MESSAGE_NEW||!clients.size)return
    let event
    try{event=JSON.parse(payload)}catch{return}
    if(event?.type!=='message.new'||!event.companyId||!event.conversationId||event.message?.conversationId!==event.conversationId)return
    const size=Buffer.byteLength(payload)
    if(pendingBytes+size>4*1024*1024){
      for(const ws of clients.keys())ws.terminate()
      return
    }
    pendingBytes+=size
    serialize(async()=>{
      const recipients=await resolveWsEventRecipientUserIds(event)
      const {rows}=await query(`SELECT d.uid,d.weysub,d.weyrev ${live}
        AND d.tenant=$1 AND d.uid=ANY($2::text[])
        AND EXISTS (SELECT 1 FROM conversation_members m WHERE m.company_id=d.tenant AND m.conversation_id=$3 AND m.participant_id=d.uid)
        AND ($3=$4::text OR ${directAccess('d.tenant','$3','d.uid')} OR EXISTS (SELECT 1 FROM de_human_groups h WHERE h.tenant=d.tenant AND h.room=$3)
          OR EXISTS (SELECT 1 FROM de16_agents a WHERE a.tenant=d.tenant
          AND a.owner=d.member AND a.direct=$3 AND NOT a.retired AND de_serves(d.tenant,a.employee,d.uid,NULL)) OR EXISTS(SELECT 1 FROM de_service_dm dm WHERE dm.tenant=d.tenant AND dm.uid=d.uid AND dm.room=$3 AND de_serves(d.tenant,dm.employee,d.uid,NULL)))`,
        [event.companyId,[...recipients],event.conversationId,group(event.companyId)])
      const allowed=new Map(rows.map(row=>[row.uid,row]))
      for(const [ws,p] of clients){
        const row=allowed.get(p.uid)
        if(!row||p.tenant!==event.companyId||ws.readyState!==ws.OPEN)continue
        if(row.weysub!==p.weysub||row.weyrev!==p.weyrev){ws.close(4401,'revoked');continue}
        if(ws.bufferedAmount>1024*1024)ws.terminate();else ws.send(payload)
      }
    }).catch(()=>{for(const ws of clients.keys())ws.terminate()}).finally(()=>{pendingBytes-=size})
  })
  await sub.subscribe(CH_MESSAGE_NEW)
  server.listen(8090,'0.0.0.0');await once(server,'listening')
  // A disable immediately followed by re-enable must not revive an idle
  // socket or an unconsumed ticket, even if both syncs land in one tick.
  return (tenant,members,owner,refreshAll=false)=>{
    if(owner||refreshAll){
      for(const [ws,p] of clients)if(p.tenant===tenant&&(refreshAll||p.member===owner)&&ws.readyState===ws.OPEN){
        try{ws.send(JSON.stringify({type:'de.rooms'}))}catch{ws.terminate()}
      }
      return
    }
    const byId=new Map(members.map(m=>[m.id,m]))
    function stale(p){
      const m=byId.get(p.member)
      return p.tenant===tenant&&(!m?.active||m.weySubject!==p.weysub||m.weyRevision!==p.weyrev)
    }
    for(const [t,item] of tickets)if(stale(item.p))tickets.delete(t)
    for(const [ws,p] of clients)if(stale(p))ws.close(4401,'revoked')
  }
}
