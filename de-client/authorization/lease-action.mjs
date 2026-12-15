// The deployment host supplies both expected and verify from trusted local configuration.
// No cached allow, no fallback to a management token, no business-task state here.
const id=x=>typeof x==='string'&&/^[A-Za-z0-9][A-Za-z0-9._:-]{0,95}$/.test(x);
const hash=x=>typeof x==='string'&&/^[a-f0-9]{64}$/.test(x);
export async function leaseAction(expected,verify,act){
  let v;try{v=await verify()}catch{return {ok:false,reason:'STATE_UNAVAILABLE'}}
  const now=Date.now(), checked=Number.isSafeInteger(v?.checked_ms)?v.checked_ms:null;
  if(v?.error)return {ok:false,reason:['EXPIRED','REVOKED','CLOCK_ROLLBACK','NOT_YET_VALID'].includes(v.error)?v.error:'STATE_UNAVAILABLE',checked_ms:checked};
  if(!hash(expected?.release_sha256)||!Number.isSafeInteger(expected?.generation)||expected.generation<1||!v||v.generation!==expected.generation||v.release_sha256!==expected.release_sha256||!['tenant','employee','host','instance','im'].every(k=>id(expected.target?.[k])&&expected.target[k]===v.target?.[k]))return {ok:false,reason:'BINDING'};
  if(checked===null||checked>now||!Number.isSafeInteger(v.expires_ms)||v.expires_ms<=checked||v.expires_ms<=now)return {ok:false,reason:'LEASE_TIME',checked_ms:checked};
  // The immediate consumer is not retried, even if its external outcome is unknown.
  return {ok:true,checked_ms:checked,expires_ms:v.expires_ms,value:await act()};
}
