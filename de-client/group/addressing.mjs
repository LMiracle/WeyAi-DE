// Pure pre-dispatch decision. Inputs must be from one authenticated IM read and an
// approved deployment, never from model output. A decision is NOT authority to send.
const yieldTurn = Object.freeze({action:'yield'});
const imperative = /^(?:(?:请你?|麻烦你?|帮我|帮忙)\s*)?(?:介绍|核对|核算|统计|汇总|查看|确认|查询|检查|整理|说明|报一下|算一下|复核)/u;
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
  // Only the authenticated IM handoff carries this field. No fallback election for agent text.
  if(detail.colleague){
    if(!detail.openRoom||members.get(detail.colleague)!=='agent'||employeeId===detail.colleague||detail.mentionsOnly)return yieldTurn;
    const calls=new Set();
    // Strip quoted speech before splitting, so a comma inside a quote cannot create a call.
    const spoken=text.replace(/“[^”]*”|「[^」]*」|『[^』]*』|"[^"]*"|`[^`]*`/gu,'…');
    if(/[“”「」『』"`]/u.test(spoken))return yieldTurn;
    for(const piece of spoken.split(/[，,。！？!?；;\n]/u)){
      const clause=piece.trim().replace(/^(?:请|麻烦|有请|辛苦)\s*/u,'');
      if(!clause||/[“”「」『』"`]/u.test(clause))continue;
      const bare=clause.replace(/^[@＠]/u,'');
      const names=emps.flatMap(p=>[p.aliases[0],...(bare!==clause?[p.id]:[])].filter(n=>n&&bare.startsWith(n)).map(n=>({id:p.id,n})));
      if(!names.length)continue;
      const longest=Math.max(...names.map(x=>x.n.length));
      const suffix=bare.slice(longest);
      if(/^负责的/u.test(suffix))continue;
      if(suffix&&!/^[\s,，:：、]|^(?:请|帮|麻烦|你|在吗|在不在|能否|可以|辛苦|说说|看看|核对|确认|查一|整理|汇总|复核|给我|来一|补充|接着|负责)/u.test(suffix))continue;
      for(const x of names)if(x.n.length===longest)calls.add(x.id);
    }
    return calls.size===1&&calls.has(employeeId)?{action:'work',text}:yieldTurn;
  }
  if(!detail.openRoom&&/[“”「」『』"`]/u.test(text)) return yieldTurn; // quoted statements aren't address syntax
  // A human authorizes a single choice from this room's approved roster.
  if(/^自主协作[：:]/u.test(text)) {
    if(!detail.freeAddress || detail.mentionsOnly || /[\r\n;；]/u.test(text))return yieldTurn;
    const m=/^自主协作[：:] *@([^\s@,，:：]+)[ ,，:：]+([^@]+)$/u.exec(text);
    if(!m || !m[2].trim())return yieldTurn;
    const named=emps.filter(e=>e.aliases[0]===m[1]);
    if(named.length!==1)return yieldTurn;
    const lead=named[0], task=m[2].trim();
    const choices=emps.filter(e=>e.id!==lead.id && /^[\p{L}\p{N}_-]{1,48}$/u.test(e.aliases[0]||'') &&
      emps.filter(p=>p.aliases[0]===e.aliases[0]).length===1);
    if(!choices.length)return yieldTurn;
    if(employeeId===lead.id)return {action:'work',select:choices.map(e=>e.aliases),text:task};
    if(!choices.some(e=>e.id===employeeId))return yieldTurn;
    return {action:'work',after:lead.id,auto:true,text:task};
  }
  // Only a human may establish both addresses. Never parse bot output as routing.
  if(/^(文件)?接力[：:]/u.test(text)) {
    if(!detail.freeAddress || detail.mentionsOnly) return yieldTurn;
    const file=text.startsWith('文件接力');
    const parts=text.slice(file?5:3).trim().split(/[;；]/u);
    if(parts.length!==2) return yieldTurn;
    const steps=[];
    for(const raw of parts){
      const m=/^@([^\s@,，:：]+)[\s,，:：]+([^@\r\n]+)$/u.exec(raw.trim());
      if(!m || !m[2].trim()) return yieldTurn;
      const matches=emps.filter(e=>e.id===m[1] || e.aliases.includes(m[1]));
      if(matches.length!==1) return yieldTurn;
      steps.push({id:matches[0].id,text:m[2].trim()});
    }
    const [first,second]=steps;
    if(first.id===second.id) return yieldTurn;
    if(first.id===employeeId) return {action:'work',text:first.text};
    if(second.id===employeeId) return {action:'work',text:second.text,after:first.id,...(file?{file:true}:{})};
    return yieldTurn;
  }
  const mine=[]; let ambiguous=false;
  for(const [index,piece] of text.split(/[;；\n]/u).entries()) {
    const clause=piece.trim(); let targets=[],task='';
    if(clause.startsWith('@')) {
      if(detail.openRoom===true && detail.namedMentions===true && !detail.mentionsOnly){
        const recipients=new Set();let rest=clause;
        while(rest.startsWith('@')){
          const part=/^@([^\s,，:：、@]+)(?=$|[\s,，:：、@])/u.exec(rest);
          if(!part)break;
          const token=part[1];rest=rest.slice(part[0].length).replace(separator,'');
          if(['all','所有人','全体成员'].includes(token)){for(const p of emps)recipients.add(p.id);continue}
          if(members.has(token)){if(members.get(token)==='agent')recipients.add(token);continue}
          const matches=emps.filter(p=>p.aliases.includes(token));
          if(matches.length===1)recipients.add(matches[0].id);
          else if(matches.length>1)ambiguous=true;
        }
        if(recipients.has(employeeId))mine.push({index,task:rest||clause});
        continue;
      }
      const mention=/^@([^\s,，:：、@]+)(?:[\s,，:：、]+|$)(.*)$/u.exec(clause);
      if(!mention) continue;
      if(emps.some(p=>p.id===mention[1])) targets=[mention[1]];
      else if(!detail.mentionsOnly && detail.namedMentions===true)
        targets=emps.filter(p=>p.aliases.includes(mention[1])).map(p=>p.id);
      if(!targets.length) continue;
      task=mention[2] || clause;
      if(mention[2].includes('@')) {ambiguous=true;continue;}
    } else {
      if(detail.mentionsOnly || clause.includes('@')) continue;
      if(/^(?:你们谁|谁来|哪位)(?:来|能|可以)?(?:核对|统计|汇总|确认|负责)/u.test(clause)) {ambiguous=true;continue;}
      const matches=emps.flatMap(p=>p.aliases.filter(a=>typeof a==='string' && a.length>0 && a.length<=48 && clause.startsWith(a)).map(alias=>({alias,id:p.id})));
      if(!matches.length) continue;
      const len=Math.max(...matches.map(m=>m.alias.length));task=clause.slice(len).replace(separator,'');
      const addressed=detail.openRoom===true || detail.freeAddress===true && /^[,，:：]/u.test(clause.slice(len).trimStart());
      if(!task || (!addressed && !imperative.test(task))) continue;
      targets=[...new Set(matches.filter(m=>m.alias.length===len).map(m=>m.id))];
    }
    if(targets.length>1) ambiguous=true;
    else if(targets[0]===employeeId) mine.push({index,task});
  }
  if(!mine.length&&!ambiguous&&detail.openRoom===true&&!detail.mentionsOnly&&!text.includes('@')) {
    const question=text.trim();
    const addressed=emps.some(p=>p.aliases.some(name=>question.startsWith(name)&&question!==name));
    const elected=emps.map(p=>p.id).sort()[0];
    if(question&&!addressed&&employeeId===elected)return {action:'work',text:question};
  }
  if(ambiguous) return config.contactId===employeeId ? {action:'clarify'} : yieldTurn;
  return mine.length ? {action:'work',text:mine.map(m=>m.task).join('；'),...(detail.clauseIndices===true?{clauses:mine.map(m=>m.index)}:{})} : yieldTurn;
}
