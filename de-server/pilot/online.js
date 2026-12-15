// The online seat never exposes the peer chat or local maintenance actions.
const ownerEntry=document.getElementById('imChat');
ownerEntry.textContent='负责人 · 自由对话与任务';
const guide=document.createElement('p');
guide.id='onlineGuide';
guide.textContent='在线 gpt-6.2-sol · 保存、冻结、批准并办理入职，在线后点「负责人 · 自由对话与任务」，选择 Agent A-sales。仅文本，未接销售表。当前私聊和最近 4 组问答将发送至 api.weytoken.com，最多 4 次，可能计费。请勿输入客户信息或密钥。离职后本场内可读历史。';
document.querySelector('header').after(guide);
for(const id of ['rules','agent','soul','memory']){const el=document.getElementById(id);if(el)el.readOnly=true;}
function fenceOnlineChat(){
 if(!departing())return;
 ownerEntry.hidden=true;ownerEntry.removeAttribute('href');
}
new MutationObserver(fenceOnlineChat).observe(document.getElementById('departureState'),{subtree:true,childList:true});
