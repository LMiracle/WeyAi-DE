
// Team trial: both ordinary sessions are issued by the signed-in workbench only after online readback.
const ownerEntry=document.getElementById('imChat');
const peerEntry=document.createElement('a');
peerEntry.id='peerChat';peerEntry.textContent='同事 · 打开协作群';peerEntry.target='_blank';peerEntry.rel='noopener noreferrer';
ownerEntry.textContent='负责人 · 打开协作群';
ownerEntry.after(document.createTextNode('　'),peerEntry);
function syncSalesLinks(){
 const url=ownerEntry.getAttribute('href');peerEntry.hidden=ownerEntry.hidden||!url;
 if(peerEntry.hidden)peerEntry.removeAttribute('href');else peerEntry.href=url.replace('/chat/','/chat-peer/');
}
new MutationObserver(syncSalesLinks).observe(ownerEntry,{attributes:true,attributeFilter:['href','hidden']});syncSalesLinks();
const guide=document.createElement('p');
guide.textContent='双岗 v0.2 · 销售与财务协作｜依次打开销售、财务，分别冻结 → 批准 → 办理入职。两人都在线后，点下方任一成员入口，在 IM 选择「销售与财务协作」。负责人也可以在 Agent A-sales 私聊发送「您好！」，双岗模式私聊仅限问候。群内试问：销售和财务，请分别统计本周销售额和退款额。样例周：11 月 30 日至 12 月 6 日。';
document.querySelector('header').after(guide);
for(const key of ['rules','host','owner']){const field=document.getElementById(key);if(field)field.setAttribute('aria-description','本机试用固定值，请勿修改')}
document.getElementById('rules').readOnly=true;
labels.TEAM_SCOPE='请保留原岗位主机、操作红线、负责人和工作群。';
labels.BOTH_EMPLOYEES_REQUIRED='请先完成销售与财务两人的入职和在线核实。';
