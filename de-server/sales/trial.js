
// Sales trial: both ordinary sessions are issued by the signed-in workbench only after online readback.
const ownerEntry=document.getElementById('imChat');
const peerEntry=document.createElement('a');
peerEntry.id='peerChat';peerEntry.textContent='同事 · 询问净额';peerEntry.target='_blank';peerEntry.rel='noopener noreferrer';
ownerEntry.textContent='负责人 · 查周报与确认';
ownerEntry.after(document.createTextNode('　'),peerEntry);
function syncSalesLinks(){
 const url=ownerEntry.getAttribute('href');peerEntry.hidden=ownerEntry.hidden||!url;
 if(peerEntry.hidden)peerEntry.removeAttribute('href');else peerEntry.href=url.replace('/chat/','/chat-peer/');
}
new MutationObserver(syncSalesLinks).observe(ownerEntry,{attributes:true,attributeFilter:['href','hidden']});syncSalesLinks();
const guide=document.createElement('p');
guide.textContent='销售办事 · 本机试用｜只读样例周 11 月 30 日至 12 月 6 日。入职后请打开两个标签页，分别选择 Agent A-sales。负责人可以问「汇总本周销售」再追问「按区域拆开」。同事问「本周销售净额是多少？」后，请负责人引用员工的口径问题，回复「按退款日扣除」。';
document.querySelector('header').after(guide);
const limits=document.getElementById('rules');if(limits)limits.readOnly=true;
