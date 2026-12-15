
// Sales trial: both ordinary sessions are issued by the signed-in workbench only after online readback.
const ownerEntry=document.getElementById('imChat');
const peerEntry=document.createElement('a');
peerEntry.id='peerChat';peerEntry.textContent='同事 · 受限净额查询';peerEntry.target='_blank';peerEntry.rel='noopener noreferrer';
ownerEntry.textContent='负责人 · 自由对话与任务';
ownerEntry.after(document.createTextNode('　'),peerEntry);
function syncSalesLinks(){
 const url=ownerEntry.getAttribute('href');peerEntry.hidden=ownerEntry.hidden||!url;
 if(peerEntry.hidden)peerEntry.removeAttribute('href');else peerEntry.href=url.replace('/chat/','/chat-peer/');
}
new MutationObserver(syncSalesLinks).observe(ownerEntry,{attributes:true,attributeFilter:['href','hidden']});syncSalesLinks();
const guide=document.createElement('p');
guide.textContent='本机开发版 · 请选择销售员工，保存、冻结、批准后办理入职。在线后点「负责人 · 自由对话与任务」，选择 Agent A-sales。可以写文案、连续追问或汇总样例周报。回此页办理离职，历史仅保留到本场结束。请勿输入真实客户数据或密钥。';
document.querySelector('header').after(guide);
const limits=document.getElementById('rules');if(limits)limits.readOnly=true;
// A prior heartbeat is never a chat entitlement after an exit intent.
function fenceChat(){
 if(!departing())return;
 document.getElementById('imStatus').textContent='已停止提供对话入口，离职结果请查看下方核验记录。';
 for(const el of [ownerEntry,peerEntry]){
  if(!el.hidden)el.hidden=true;
  if(el.hasAttribute('href'))el.removeAttribute('href');
 }
}
new MutationObserver(fenceChat).observe(document.getElementById('departureState'),{subtree:true,childList:true});
// Current observation and last successful action are deliberately separate.
const pilotOps=document.createElement('section');pilotOps.id='pilotOps';pilotOps.hidden=true;
$('departure').before(pilotOps);
const opsHeading=document.createElement('h3');opsHeading.textContent='员工运行与维护';
const opsStatus=document.createElement('p');opsStatus.id='opsStatus';opsStatus.setAttribute('role','status');
const opsNote=document.createElement('p');opsNote.textContent='停用保留工作区和会话，不等于离职。1.0.1 支持按区域净额排名。请在对话回复完成后操作。';
const opsLabels={read:'核对运行状态',pause:'停用',resume:'恢复',upgrade:'升级至 1.0.1',rollback:'回退至 1.0.0'};
pilotOps.append(opsHeading,opsStatus,opsNote);
const opsButtons={};let opsEpoch=0,opsWorking=false;
for(const [action,label] of Object.entries(opsLabels)){
 const b=document.createElement('button');b.type='button';b.id='ops_'+action;b.textContent=label;
 b.onclick=()=>readPilot(action);pilotOps.append(b,document.createTextNode(' '));opsButtons[action]=b;
}
function canMaintain(){return !!(current?.digest&&current?.delivery?.state==='config_installed'&&current.departure?.deployment&&writable()&&!dirty&&!departing())}
function opsControls(v){
 for(const [k,b] of Object.entries(opsButtons)){
  b.hidden=!(k==='read'||(v?.state==='running'&&(k==='pause'||k===(v.version==='1.0.0'?'upgrade':'rollback')))||(v?.state==='paused'&&k==='resume'));
  b.disabled=opsWorking||busy||!canMaintain();
 }
}
async function readPilot(action='read'){
 if(opsWorking||busy||!canMaintain())return;
 const selected=current,token=++opsEpoch,org=tenant.tenant.org;
 const valid=()=>token===opsEpoch&&current===selected&&tenant?.tenant.org===org&&canMaintain();
 const route=path(org,selected.employee)+'/maintenance/'+selected.digest;
 const previous=opsStatus.dataset.generation;
 opsWorking=true;opsControls(null);opsStatus.textContent='正在核对当前员工进程与工作区…';let v=null;
 try{
  v=await api(route);if(!valid())return;
  if(action!=='read'){
   if(String(v.generation)!==previous)throw Error('员工状态已经变化，请重新核对。');
   if(confirm(`${opsLabels[action]} ${selected.profile.name}（${selected.employee}）？\n主机：${selected.profile.host}，当前程序：${v.version}。仅作用于该员工，保留工作区及会话。`)){
    opsStatus.textContent='正在'+opsLabels[action]+'，请勿重复操作…';
    ownerEntry.hidden=true;ownerEntry.removeAttribute('href');
    const ack=await api(route+'/'+action,{generation:v.generation,anchor:v.anchor});
    if(!valid())return;v=await api(route);if(!valid())return;
    if(!ack.last||ack.last.action!==action||v.last?.request_id!==ack.last.request_id)throw Error('回执不匹配');
   }
  }
  const summary=v.state==='running'?'已核实在线':v.state==='paused'?'已停用，工作区已保留':'结果未知，仅可核对';
  opsStatus.dataset.generation=String(v.generation);opsStatus.dataset.state=v.state;
  opsStatus.textContent=`${selected.employee} · ${summary} · 程序 ${v.version} · 第 ${v.generation} 次变更`+(v.last?'。上次成功：'+opsLabels[v.last.action]:'');
  if(v.state!=='running'){
   ownerEntry.hidden=true;ownerEntry.removeAttribute('href');$('imStatus').textContent=summary;
  }else if(action!=='read'){$('checkIM').click()}
 }catch(e){
  v=null;if(valid()){
   opsStatus.dataset.state='unknown';delete opsStatus.dataset.generation;
   opsStatus.textContent=e.message==='TURN_IN_PROGRESS'?'员工还在处理消息，回复后请核对状态。':'暂未核实：'+e.message+'。请只核对状态，不要重复提交。';
  }
 }finally{opsWorking=false;opsControls(valid()?v:null)}
}
function refreshPilot(){
 pilotOps.hidden=!canMaintain();
 if(pilotOps.hidden){++opsEpoch;opsControls(null);return}
 if(!opsWorking&&!busy)readPilot();
}
new MutationObserver(refreshPilot).observe($('departureFacts'),{subtree:true,childList:true});
new MutationObserver(()=>{if(!ownerEntry.hidden)refreshPilot()}).observe(ownerEntry,{attributes:true,attributeFilter:['hidden']});
refreshPilot();

