// Negative preflight only. An unchanged snapshot is never an ordinary-send permit.
const token=x=>typeof x==='string' && x.length>0 && x.length<=160;
function revisions(s) {
  if(!Array.isArray(s.basis)||!s.basis.length||s.basis.length>256)return null;
  const map=new Map();for(const b of s.basis){if(!b||!token(b.id)||!token(b.revision)||map.has(b.id))return null;map.set(b.id,b.revision)}
  return map.has(s.rootId)?map:null;
}
export function checkDraft(before,now){
  if(!before||!now||now.isMember!==true)return 'yield';
  if(['orgId','groupId','employeeId','rootId','cursor'].some(k=>!token(before[k])||before[k]!==now[k]))return 'yield';
  const a=revisions(before),b=revisions(now);if(!a||!b||a.size!==b.size)return 'yield';
  for(const [k,v] of a)if(b.get(k)!==v)return 'yield';
  return 'conditional-only';
}
