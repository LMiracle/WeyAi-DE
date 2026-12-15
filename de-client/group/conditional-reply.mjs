// cli is bound by the host to one authenticated employee. The model supplies text, never a cursor or recipient.
const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;
const isId = s => typeof s === 'string' && /^[A-Za-z0-9_][\w.:-]{0,159}$/.test(s);

export async function openGroupDraft(cli, {org, employee, room, root}) {
  if (![org, employee, room, root].every(isId)) throw new Error('invalid group binding');
  const snapshot = await cli(['messages', room, '--json', '--de-snapshot']);
  if (snapshot?.exitCode !== 0) throw new Error('group snapshot unavailable');
  const data = JSON.parse(snapshot.text);
  if (!data || typeof data.cursor !== 'string' || !uuid.test(data.cursor) ||
      !Array.isArray(data.messages) || !data.messages.some(m => m?.id === root)) {
    throw new Error('incomplete group snapshot');
  }
  const cursor = data.cursor;
  let consumed = false;
  return Object.freeze({
    messages: data.messages,
    async publish(text) {
      if (consumed) throw new Error('draft consumed');
      if (typeof text !== 'string' || !text.trim() || Buffer.byteLength(text) > 32768) throw new Error('invalid reply');
      consumed = true;
      let result;
      try { result = await cli(['reply', room, '--quote', root, '--de-cursor', cursor, '--', text]); }
      catch { return {state:'delivery_unknown'}; }
      const effects = result?.sideEffects;
      if (!Array.isArray(effects)) return {state:'delivery_unknown'};
      if (result.ok === false && result.exitCode === 2 && effects.length === 0) {
        if (typeof result.text === 'string' && result.text.startsWith('HELD — your reply NOT sent. ')) {
          return {state:'held', reason:'peer_update'};
        }
        if (result.text === 'DE_GROUP_CHANGED') return {state:'stale', reason:result.text};
        if (result.text === 'DE_GROUP_BASELINE_REQUIRED') return {state:'blocked', reason:result.text};
      }
      const fx = effects[0];
      if (result?.exitCode === 0 && effects.length === 1 && isId(fx?.messageId) &&
          fx.companyId === org && fx.conversationId === room && fx.authorId === employee && fx.quotedMessageId === root) {
        return {state:'sent', id:fx.messageId};
      }
      // Non-DE failures and unverified side effects are not safe to retry automatically.
      return {state:'delivery_unknown'};
    }
  });
}
