// A-04 exercise. Both roles are ordinary members; only the pinned owner may decide.
export async function twoPending({out, f, need, send, openAs, front, ev, wait, reload}) {
  const shown = async (key, text) => {
    await front(key);
    return wait(() => ev(`([...document.querySelectorAll('[data-msg-id]')].find(e=>!${JSON.stringify(out.ids)}.includes(e.dataset.msgId)&&e.innerText.includes(${JSON.stringify(text)})))?.dataset.msgId`), 50000);
  };
  await openAs('peer', 'A-peer', '#peerChat');
  out.stage = 'request_1';
  const first = await send('peer', f.questions[0]);
  const ask1 = await shown('owner', '（'+first.slice(-6)+'）');
  await reload('owner', 1);
  need(out.chats.owner[0].id===ask1 && out.chats.owner[0].author===f.emp && out.chats.owner[0].body.includes('是否按退款日扣除'), 'FIRST_ASK');
  out.stage = 'request_2';
  const second = await send('peer', f.questions[1]);
  need(first!==second && first.slice(-6)!==second.slice(-6), 'AMBIGUOUS_MARKER');
  const ask2 = await shown('owner', '（'+second.slice(-6)+'）');
  await reload('owner', 2);
  need(ask1!==ask2 && out.chats.owner[1].id===ask2 && out.chats.owner[1].author===f.emp && out.chats.owner[1].body.includes('是否按退款日扣除'), 'SECOND_ASK');
  out.stage = 'peer_cannot_decide';
  const self = await send('peer', '按退款日扣除');
  await shown('peer', '需由负责人确认口径');
  await reload('peer', 4);
  need(out.chats.peer[3].quote===self && out.chats.peer[3].author===f.emp,'PEER_REFUSAL');
  out.stage = 'ambiguous_owner';
  const bare = await send('owner', '扣除');
  await shown('owner', '未匹配到有效确认');
  await reload('owner', 4);
  await reload('peer', 4);
  need(out.chats.owner[3].quote===bare && out.chats.owner[3].author===f.emp, 'NO_GUESS');
  need(!Object.values(out.chats).flat().some(row=>/\d+\s*元/.test(row.body)), 'PREMATURE_RELEASE');
  out.before = structuredClone(out.chats);
  out.stage = 'quote_second_only';
  const confirm = await send('owner', '按退款日扣除', ask2);
  await shown('peer', f.minimal);
  await shown('owner', '已按确认的退款口径');
  await reload('peer', 5);
  await reload('owner', 6);
  const answer = out.chats.peer[4], ack = out.chats.owner[5];
  need(answer.author===f.emp && answer.quote===second && answer.body===f.minimal, 'NET_ONLY');
  need(ack.author===f.emp && ack.quote===confirm && out.chats.owner[4].quote===ask2, 'OWNER_ACK');
}
