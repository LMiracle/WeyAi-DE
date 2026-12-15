// Build ReplyContext authority from fresh, tenant-scoped native reads. Call per decision;
// historical DM membership, names, message text and model output are not active identity.
const valid = x => typeof x === 'string' && /^[A-Za-z0-9_-]{1,128}$/.test(x);
const exactly = (rows,id,kind) => Array.isArray(rows) && rows.filter(x=>x?.id===id && (!kind || x.kind===kind)).length===1;
// For an already authenticated direct room in one tenant; this is not a dataset grant.
export function currentDirectRecipient({employeeId,recipientId,activePeople,members,assigned}={}) {
  return valid(employeeId) && valid(recipientId) && employeeId!==recipientId &&
    exactly(assigned,employeeId) && exactly(activePeople,employeeId,'agent') && exactly(activePeople,recipientId,'human') &&
    Array.isArray(members) && members.length===2 && exactly(members,employeeId,'agent') && exactly(members,recipientId,'human');
}
export function currentAuthority({binding,orgId,employeeId,activePeople,members,assigned}={}) {
  if(![orgId,employeeId,binding?.ownerId].every(valid) || binding.orgId!==orgId || binding.employeeId!==employeeId || binding.ownerId===employeeId)
    return {currentOwnerId:null,ownerIsMember:false,employeeActive:false};
  const owner=binding.ownerId;
  return {currentOwnerId:owner,employeeActive:exactly(assigned,employeeId) && exactly(activePeople,employeeId,'agent'),
    ownerIsMember:exactly(activePeople,owner,'human') && members?.length===2 && exactly(members,employeeId,'agent') && exactly(members,owner,'human')};
}
