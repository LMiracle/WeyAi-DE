// Pure pre-dispatch decision. Inputs must be from one authenticated IM read and an
// approved deployment, never from model output. A decision is NOT authority to send.
const yieldTurn = Object.freeze({action:'yield'});
const imperative = /^(?:(?:请你?|麻烦你?|帮我|帮忙)\s*)?(?:核对|核算|统计|汇总|查看|确认|查询|检查|整理|说明|报一下|算一下|复核)/u;
const separator = /^[\s,，:：、]+/u;
const id = s => typeof s === 'string' && /^[\w.-]{1,128}$/u.test(s);
export function groupDecision({employeeId,config,room,event},detail={}) {
  if (!config || !room || !event || !id(employeeId) || !id(config.orgId) || !id(config.groupId) ||
      config.orgId!==room.orgId || config.orgId!==event.orgId || config.groupId!==room.id || room.id!==event.groupId ||
      event.kind!=='text' || typeof event.text!=='string' || event.text.length>4000 ||
      !Array.isArray(room.members) || !Array.isArray(config.employees)) return yieldTurn;
  const members=new Map(room.members.map(p=>[p.id,p.kind]));
  if(members.size!==room.members.length || members.get(event.authorId)!=='human' || members.get(employeeId)!=='agent') return yieldTurn;
  const emps=config.employees.filter(p=>id(p.id) && members.get(p.id)==='agent' && Array.isArray(p.aliases));
  if(new Set(emps.map(p=>p.id)).size!==emps.length || !emps.some(p=>p.id===employeeId)) return yieldTurn;
  const text=event.text;
  if(/[“”「」『』"`]/u.test(text)) return yieldTurn; // quoted statements aren't address syntax
  const mine=[]; let ambiguous=false;
  for(const [index,piece] of text.split(/[;；\n]/u).entries()) {
    const clause=piece.trim(); let targets=[],task='';
    if(clause.startsWith('@')) {
      const mention=/^@([\w.-]+)(?:[\s,，:：、]+|$)(.*)$/u.exec(clause);
      if(!mention || !emps.some(p=>p.id===mention[1])) continue;
      targets=[mention[1]]; task=mention[2] || clause;
      if(mention[2].includes('@')) {ambiguous=true;continue;}
    } else {
      if(detail.mentionsOnly || clause.includes('@')) continue;
      if(/^(?:你们谁|谁来|哪位)(?:来|能|可以)?(?:核对|统计|汇总|确认|负责)/u.test(clause)) {ambiguous=true;continue;}
      const matches=emps.flatMap(p=>p.aliases.filter(a=>typeof a==='string' && a.length>0 && a.length<=48 && clause.startsWith(a)).map(alias=>({alias,id:p.id})));
      if(!matches.length) continue;
      const len=Math.max(...matches.map(m=>m.alias.length));task=clause.slice(len).replace(separator,'');
      if(!imperative.test(task)) continue;
      targets=[...new Set(matches.filter(m=>m.alias.length===len).map(m=>m.id))];
    }
    if(targets.length>1) ambiguous=true;
    else if(targets[0]===employeeId) mine.push({index,task});
  }
  if(ambiguous) return config.contactId===employeeId ? {action:'clarify'} : yieldTurn;
  return mine.length ? {action:'work',text:mine.map(m=>m.task).join('；'),...(detail.clauseIndices===true?{clauses:mine.map(m=>m.index)}:{})} : yieldTurn;
}
