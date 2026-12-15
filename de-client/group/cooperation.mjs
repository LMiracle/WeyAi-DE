import {groupDecision} from './addressing.mjs';
const quiet=Object.freeze({action:'yield'}),id=s=>typeof s==='string'&&/^[\w.-]{1,128}$/.test(s);
export function cooperation(policy){
  if(!policy || !id(policy.org)||!id(policy.group)||!id(policy.contact)||!Array.isArray(policy.audience)||policy.audience.length!==4||policy.audience.some(x=>!id(x))||new Set(policy.audience).size!==4||!policy.audience.includes(policy.contact))throw Error('COOP_BINDING');
  const allowed=[...policy.audience].sort().join('|');
  return Object.freeze({
    route(c,origin,members){
      if(c.org!==policy.org||c.group!==policy.group||origin.author_id!==c.human||members.map(x=>x.id).sort().join('|')!==allowed||!c.employees.some(x=>x.id===policy.contact)||!c.employees.every(e=>members.some(m=>m.id===e.id&&m.kind==='agent'))||!members.some(m=>m.kind==='human'&&m.id===c.human))return quiet;
      const determine=employeeId=>groupDecision({employeeId,config:{orgId:c.org,groupId:c.group,employees:c.employees,contactId:policy.contact},room:{id:c.group,orgId:c.org,members},event:{orgId:c.org,groupId:c.group,kind:origin.kind,text:origin.body,authorId:origin.author_id}});
      const mine=determine(c.employee);if(mine.action!=='work')return mine;
      // Serialize only drafting for this root, not unrelated conversations. An offline peer is not a permanent dependency.
      const owners=c.employees.filter(e=>determine(e.id).action==='work');return {...mine,after:owners.length===2 && owners[1].id===c.employee?owners[0].id:null};
    },
    stage(root,messages,after){
      const i=messages.findIndex(m=>m.id===root.id);if(i<0)return 'hold';const tail=messages.slice(i+1);
      if(!tail.length)return after?'wait':'ready';
      if(tail.length!==1||!after)return 'hold';const [p]=tail;
      return p.kind==='text'&&p.sequence===root.sequence+1&&p.author_id===after&&p.quoted_message_id===root.id?'ready':'hold';
    },
    question:'这项工作需要销售还是财务处理？请指定一位。',
  });
}
