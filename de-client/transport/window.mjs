// The caller fetches one *authorized*, chronological unfiltered native DM window.
// Global native sequences can skip; membership, edits and de-dup are separate gates.
const good=x=>typeof x==='string'&&/^[\w.:-]{1,160}$/.test(x);
export function afterAnchor(scope,anchor,rows){
  const fail=()=>{throw new Error('HISTORY_UNVERIFIED')};
  if(!anchor||!Array.isArray(rows)||rows.length>200||!['org','employee','room'].every(k=>good(scope?.[k])&&scope[k]===anchor[k])||!good(anchor.id)||!Number.isSafeInteger(anchor.seq)||anchor.seq<0)fail();
  let last=-1,index=-1;const ids=new Set();
  for(const [i,r] of rows.entries()){
    if(!good(r?.id)||ids.has(r.id)||!Number.isSafeInteger(r.sequence)||r.sequence<=last)fail();ids.add(r.id);last=r.sequence;
    if(r.id===anchor.id){if(last!==anchor.seq)fail();index=i}
  }
  if(index<0)fail();return rows.slice(index+1);
}
