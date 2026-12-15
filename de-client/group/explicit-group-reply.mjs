// Explicit local supervisor operation, not a model tool or a grant implied by an observation.
import {createHash} from 'node:crypto';
import {isDeepStrictEqual as same} from 'node:util';
const consumed=new WeakSet();
const id=s=>typeof s==='string'&&/^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$/.test(s);
const uuid=s=>typeof s==='string'&&/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(s);
const hex=s=>typeof s==='string'&&/^[a-f0-9]{64}$/.test(s);
const rejected=new Set(['DE_GROUP_BASELINE_REQUIRED','DE_GROUP_CHANGED','DE_GROUP_ROSTER_CHANGED','DE_GROUP_NOT_AVAILABLE']);
function safeText(s){return typeof s==='string'&&s.length>0&&s.trim()===s&&Buffer.byteLength(s)<=4096&&!s.startsWith('-')&&!/[\u0000-\u001f\u007f\uFEFF\\]|<\/?(?:tool_call|function_call)>/iu.test(s)}
export async function submitApprovedGroupReply(handle,scope,grant,text,ops){
  if(consumed.has(handle))return {state:'consumed'};
  let request,info,b;
  try{
    const a=scope.approval;b=scope.binding;info=handle.describe();const now=Math.floor(Date.now()/1000);
    if(!safeText(text)||!id(info.root)||!Number.isSafeInteger(info.sequence)||info.sequence<1||info.sequence>=2147483647||!uuid(info.messageVersion)||!uuid(info.memberVersion)||!id(a.group)||!hex(info.envelope)||!hex(a.route_digest)||!Number.isSafeInteger(a.route_revision)||info.routeRevision!==a.route_revision||info.routeDigest!==a.route_digest||!Number.isSafeInteger(grant?.expires)||grant.expires<=now||grant.expires>a.expires||!Number.isSafeInteger(a.expires)||!Array.isArray(info.clauses)||!info.clauses.length)return {state:'not_submitted'};
    const expected={format:'de-explicit-group-reply/1',binding:b,group:a.group,...info,textSha256:createHash('sha256').update(text).digest('hex'),expires:grant.expires};
    if(!same(grant,expected)||ops.installed(scope)!==info.envelope)return {state:'not_submitted'};
    request={room:a.group,root:info.root,sequence:info.sequence,messageVersion:info.messageVersion,memberVersion:info.memberVersion,text};
    consumed.add(handle); // reserve before any await; never retry on an ambiguous outcome
    if(await handle.recheck()!=='unchanged_readonly'||ops.installed(scope)!==info.envelope||Date.now()>=grant.expires*1000)return {state:'not_submitted'};
  }catch{return {state:'not_submitted'}}
  try{
    const r=await ops.send(request),fx=r?.sideEffects;
    if(Array.isArray(fx)&&!fx.length&&r.ok===false&&r.exitCode===2&&rejected.has(r.text))return {state:'rejected',reason:r.text};
    if(Array.isArray(fx)&&fx.length===1&&r.ok===true&&r.exitCode===0){const e=fx[0];if(e?.event==='message.posted'&&e.command==='reply'&&e.medium==='chat'&&e.companyId===b.target.workspace&&e.authorId===b.target.employee&&e.conversationId===request.room&&e.quotedMessageId===request.root&&id(e.messageId)&&e.messageId!==request.root&&e.sequence===request.sequence+1&&e.attachment===false)return {state:'sent',id:e.messageId}}
  }catch{}return {state:'delivery_unknown'};
}
