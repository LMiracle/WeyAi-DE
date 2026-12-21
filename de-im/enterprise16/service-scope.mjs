// IM owns room membership; only the authenticated control plane may change rules.
import {createHash} from 'node:crypto'
export async function serviceScopes({query,one,need,group,transaction}){
  await query(`ALTER TABLE de16_people ADD COLUMN IF NOT EXISTS department_id text;
    CREATE TABLE IF NOT EXISTS de_service_scope(tenant text,employee text,rules jsonb NOT NULL,revision integer NOT NULL,PRIMARY KEY(tenant,employee));
    CREATE TABLE IF NOT EXISTS de_service_dm(tenant text,employee text,uid text,room text UNIQUE,PRIMARY KEY(tenant,employee,uid));
    CREATE OR REPLACE FUNCTION de_serves(t text,e text,u text,r text) RETURNS boolean LANGUAGE sql STABLE AS $$
      SELECT EXISTS(SELECT 1 FROM de16_agents a JOIN de16_people d ON d.tenant=a.tenant AND d.uid=u AND d.active
        LEFT JOIN de_service_scope s ON s.tenant=a.tenant AND s.employee=a.employee
        WHERE a.tenant=t AND a.employee=e AND NOT a.retired AND a.direct IS NOT NULL AND
        (CASE WHEN s.employee IS NULL THEN (a.owner=d.member OR r IS NOT NULL) ELSE
          (s.rules->>'all')::boolean OR (s.rules->'members') ? d.member OR (s.rules->'departments') ? d.department_id OR
          (r IS NOT NULL AND (s.rules->'groups') ? r) END))
    $$`)
  async function groups(t,e){
    return (await query(`SELECT c.id,c.title AS name FROM conversations c JOIN conversation_members m ON m.company_id=c.company_id AND m.conversation_id=c.id
      WHERE c.company_id=$1 AND m.participant_id=$2 AND c.kind='group' AND (c.id=$3 OR EXISTS(SELECT 1 FROM de_human_groups h WHERE h.tenant=$1 AND h.room=c.id))
      AND NOT EXISTS(SELECT 1 FROM de_service_dm dm WHERE dm.tenant=$1 AND dm.room=c.id) ORDER BY c.id`,[t,e,group(t)])).rows
  }
  async function admin(t,b){
    const e=b.employee
    need(typeof e==='string'&&await one('SELECT 1 FROM de16_agents WHERE tenant=$1 AND employee=$2 AND NOT retired AND direct IS NOT NULL',[t,e]),404)
    const options=await groups(t,e)
    if('rules' in b){
      const r=b.rules
      need(Number.isInteger(b.revision)&&b.revision>=0&&r&&Object.keys(r).sort().join(',')==='all,departments,groups,members'&&typeof r.all==='boolean')
      for(const k of ['departments','members','groups'])need(Array.isArray(r[k])&&r[k].length<=1000&&r[k].every(x=>typeof x==='string'&&x.length>0&&x.length<=128)&&new Set(r[k]).size===r[k].length)
      const count=r.groups.length+r.members.length+r.departments.length
      need(r.all?count===0:count>0)
      need(r.groups.every(id=>options.some(x=>x.id===id)),403)
      const members=(await query('SELECT member,department_id FROM de16_people WHERE tenant=$1 AND active',[t])).rows
      need(r.members.every(id=>members.some(m=>m.member===id)),403)
      need(r.departments.every(id=>members.some(m=>m.department_id===id)||(b.validDepartments||[]).includes(id)),403)
      await transaction(async q=>{
        if(b.departmentMap){
          await q(`UPDATE de16_people SET department_id=($2::jsonb)->>member WHERE tenant=$1 AND active`,[t,JSON.stringify(b.departmentMap)])
        }
        const old=await q('SELECT revision FROM de_service_scope WHERE tenant=$1 AND employee=$2 FOR UPDATE',[t,e]);need((old.rows[0]?.revision??0)===b.revision,409)
        await q(`INSERT INTO de_service_scope VALUES($1,$2,$3::jsonb,$4) ON CONFLICT(tenant,employee) DO UPDATE SET revision=excluded.revision,rules=excluded.rules`,[t,e,JSON.stringify(r),b.revision+1])
      })
    }
    const policy=await one('SELECT rules,revision FROM de_service_scope WHERE tenant=$1 AND employee=$2',[t,e])
    return {groups:options,revision:policy?.revision??0,rules:policy?.rules??null}
  }
  // A private service room uses the agent's isolated room runtime, never the owner's direct workspace.
  async function ensureRooms(p){
    const t=p.tenant
    const {rows}=await query(`SELECT a.employee,x.name FROM de16_agents a JOIN participants x ON x.company_id=a.tenant AND x.id=a.employee
      WHERE a.tenant=$1 AND a.owner<>$2 AND de_serves($1,a.employee,$3,NULL) AND NOT EXISTS(SELECT 1 FROM de_service_dm dm WHERE dm.tenant=$1 AND dm.employee=a.employee AND dm.uid=$3)`,[t,p.member,p.uid])
    for(const a of rows){
      const room='svc-'+createHash('sha256').update(JSON.stringify([t,a.employee,p.uid])).digest('hex').slice(0,40)
      await transaction(async q=>{
        await q(`INSERT INTO conversations(id,kind,title,members,pinned,company_id) VALUES($1,'group',$2,$3::jsonb,false,$4)`,[room,a.name,JSON.stringify([p.uid,a.employee]),t])
        await q('INSERT INTO conversation_counters(conversation_id,next_sequence) VALUES($1,1)',[room])
        await q('INSERT INTO de_service_dm VALUES($1,$2,$3,$4)',[t,a.employee,p.uid,room])
        await q('INSERT INTO de_group_seats(company_id,conversation_id,employee,joined_after) VALUES($1,$2,$3,0)',[t,room,a.employee])
      })
    }
  }
  async function permitted(t,room,e,uid){
    const row=await one(`SELECT de_serves($1,$2,$3,CASE WHEN dm.room IS NULL THEN c.id ELSE NULL END) AS allowed
      FROM conversations c JOIN conversation_members m ON m.company_id=c.company_id AND m.conversation_id=c.id AND m.participant_id=$3
      LEFT JOIN de_service_dm dm ON dm.tenant=c.company_id AND dm.room=c.id
      WHERE c.company_id=$1 AND c.id=$4 AND c.kind='group' AND (dm.room IS NULL OR (dm.uid=$3 AND dm.employee=$2))`,[t,e,uid,room])
    return !!row?.allowed
  }
  function guard(req,res,next){
    if(!/^\/de-group-events(?:-v2)?\//.test(req.path))return next()
    const send=res.json.bind(res)
    res.json=data=>{
      if(!data?.message?.author||!data.workspace||!data.employee)return send(data)
      const {message,workspace,employee,group:room}=data
      permitted(workspace,room,employee,message.author).then(ok=>{
        if(!ok)data.message={id:message.id,sequence:message.sequence,skip:true}
        send(data)
      }).catch(()=>res.status(503).end())
      return res
    }
    next()
  }
  return {admin,ensureRooms,guard,permitted}
}
