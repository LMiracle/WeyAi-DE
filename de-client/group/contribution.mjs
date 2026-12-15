// One group turn. `open` must be bound to the same authenticated room, employee and root throughout.
// `result` is the caller's minimal permitted projection, not permission to reuse or disclose it.
// `review` is a render-or-yield operation, not a second tool-enabled business turn.
export async function sendGroupContribution({open, mayDisclose, prepare, review}) {
  const allowed = async (messages, phase) => (await mayDisclose(messages, phase)) === true;
  const initial = await open();
  if (!await allowed(initial.messages, 'prepare')) return {state:'denied'};
  const contribution = await prepare(initial.messages);
  if (!contribution) return {state:'yield'};
  if (!await allowed(initial.messages, 'publish')) return {state:'denied'};
  const first = await initial.publish(contribution.text);
  if (first.state !== 'stale' && first.state !== 'held') return first;

  const fresh = await open();
  if (!await allowed(fresh.messages, 'review-input')) return {state:'denied'};
  const replacement = await review(fresh.messages, contribution.result);
  if (replacement === null) return {state:'yield'};
  if (!await allowed(fresh.messages, 'review-output')) return {state:'denied'};
  // At most one revised attempt. The new snapshot is used only for the reviewed text.
  return fresh.publish(replacement);
}
