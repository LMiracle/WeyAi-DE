// Bind a verified reply to its discussion using Cumora's native quote, never prose, order or display name.
// Input is supplied by the employee's trusted transport, not by the LLM or message body.
const id = x => typeof x === 'string' && /^[A-Za-z0-9_-]{1,128}$/.test(x);
const pair = (a,b) => JSON.stringify([a,b]);
const fields = ['orgId','employeeId','ownerId','managerDm','questionId','originDm','originId','requesterId'];
const ignore = () => ({action:'ignore'});
const clarify = () => ({action:'clarify',text:'请引用你要确认的那条问题，再说明退款是否扣除。'});
function requireOk(ok, code) { if (!ok) throw new Error(code); }
function retain(map,k,v,limit) {
  map.set(k,v);
  if (map.size>limit) map.delete(map.keys().next().value);
}

export class ReplyContext {
  #scope; #capacity; #historySize;
  #pending=new Map(); #origins=new Map(); #seen=new Map(); #finished=new Map();
  constructor({orgId,employeeId,ownerId,maxPending=128}) {
    requireOk([orgId,employeeId,ownerId].every(id) && employeeId!==ownerId,'INVALID_DEPLOYMENT');
    requireOk(Number.isSafeInteger(maxPending) && maxPending>=1 && maxPending<=1024,'INVALID_LIMIT');
    this.#scope={orgId,employeeId,ownerId};this.#capacity=maxPending;this.#historySize=Math.max(256,4*maxPending);
  }
  get pendingCount(){return this.#pending.size;}
  remember(row) {
    requireOk(row && fields.every(k=>id(row[k])) && Object.keys(this.#scope).every(k=>row[k]===this.#scope[k]),'INVALID_BINDING');
    requireOk(row.managerDm!==row.originDm && row.originId!==row.questionId && row.requesterId!==row.employeeId,'INVALID_DISCUSSION');
    const q=pair(row.managerDm,row.questionId), o=pair(row.originDm,row.originId);
    const previous=this.#pending.get(q)??this.#finished.get(q);
    if(previous){requireOk(fields.every(k=>previous[k]===row[k]),'CONFLICTING_QUESTION');return;}
    requireOk(!this.#origins.has(o),'CONFLICTING_ORIGIN');requireOk(this.#pending.size<this.#capacity,'PENDING_LIMIT');
    this.#pending.set(q,Object.freeze(Object.fromEntries(fields.map(k=>[k,row[k]]))));this.#origins.set(o,q);
  }
  resolve(event,authority) {
    const {orgId,employeeId,ownerId}=this.#scope;
    if(!event || event.orgId!==orgId || event.employeeId!==employeeId || event.authorId!==ownerId ||
       authority?.currentOwnerId!==ownerId || authority.ownerIsMember!==true || authority.employeeActive!==true ||
       !id(event.dm) || !id(event.messageId) || (event.quoteId!=null && !id(event.quoteId)) || event.quoteId===event.messageId) return ignore();
    const msg=pair(event.dm,event.messageId);if(this.#seen.has(msg))return ignore();
    const ref=event.quoteId==null?null:pair(event.dm,event.quoteId), row=ref && this.#pending.get(ref);
    if(!row){
      if(ref && this.#finished.has(ref))return ignore();
      // A manager can have many conversations. Never send a clarification in an unrelated DM.
      if (![...this.#pending.values()].some(r=>r.managerDm===event.dm))return ignore();
      retain(this.#seen,msg,true,this.#historySize);return clarify();
    }
    // A quotation selects a source, not a policy decision. Only this explicitly supported basis permits a read.
    if(typeof event.text!=='string' || !/^(?:扣除|按退款日扣除退款)[。！!]?$/u.test(event.text.trim())) {
      retain(this.#seen,msg,true,this.#historySize);return {action:'clarify',text:'这条讨论的退款口径还未确认。请说明是否按退款日扣除退款；确认前我不会生成报表。'};
    }
    retain(this.#seen,msg,true,this.#historySize);this.#pending.delete(ref);this.#origins.delete(pair(row.originDm,row.originId));
    retain(this.#finished,ref,row,this.#historySize);
    // A routing decision, NOT data authorization and NOT an acknowledgement of successful tool execution or send.
    return {action:'resume',originDm:row.originDm,originId:row.originId,requesterId:row.requesterId,questionId:row.questionId,decisionId:event.messageId};
  }
}
