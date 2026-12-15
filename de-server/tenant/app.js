'use strict';
const $=id=>document.getElementById(id), kinds={groups:['group','配置的工作群'],skills:['skill','可选技能'],plugins:['plugin','已登记的 DSH 插件']};
const labels={INSTALL_CHECK_CHANGED:'原派发记录或目标绑定已变化，未核实。请重新打开员工档案，不要重装。',INSTALL_CHECK_UNAVAILABLE:'原目标暂不可读，仍待核对，未重发安装。',TARGET_RECEIPT:'目标安装回执与原修订不一致，仍待核对。',RESOURCE_REMOVAL_CHANGED:'资源状态已变化，未保存。请先保留本页改动，再重新打开员工核对停用项。',CANDIDATE_CHANGED:'冻结配置校验不一致，无法安全复核。请联系运维核对历史版本。',DOCKER_PREPAIRED_REQUIRED:'此 Docker 部署目前需要已配对的专属设备。',DOCKER_DEPARTURE_UNSUPPORTED:'Docker 席位暂不支持从此处办理离职。',DOCKER_REPLACE_RECONCILE:'容器替换结果待核实，不要重复操作。',DOCKER_REPLACE_PRECONDITION:'容器已改变或已有未决操作；请刷新并核对实际实例。',PAIR_CONTROLLED:'当前版本使用定向配对。先办理入职或核对原配对回执。',PAIR_BROKER_NOT_READY:'席位配对服务未就绪，尚未派发。就绪后可再次办理。',PAIR_RECONCILE_REQUIRED:'设备或私聊绑定尚未核实。请只读核对原配对结果，不会重复创建设备。',STARTER_NOT_READY:'该席位的启动服务尚未准备好。本次未派发，请运维就绪后再启用。',STARTER_REGISTRATION_REQUIRED:'请先为已安装的版本登记员工设备、负责人房间与企业 IM 入口。',ACTIVATION_RECONCILE:'无法确认启动是否成功。请核对员工在线状态，不要重复启动。',TEXT_ONLY_PROFILE_REQUIRED:'该入口仅支持负责人纯文本私聊，不能启用已选择群或插件的版本。',SIGN_IN:'本机管理会话无效或已过期，请用启动器重新进入。',FORBIDDEN:'当前企业仅允许查看。',NOT_FOUND:'企业或员工不可访问，请重新进入工作台。',REVISION_CHANGED:'配置已被修改。请先保留本页改动，重新打开员工后再编辑。',RESOURCE_UNAVAILABLE:'所选负责人、主机或扩展已不可用，请重新选择。'};
let tenant=null,current=null,gen=0,busy=false,dirty=false;
function msg(s,bad=false){$('status').textContent=s;$('status').classList.toggle('error',bad)}
async function api(path,body){let r=await fetch(path,{method:body?'POST':'GET',headers:body?{'Content-Type':'application/json'}:{},body:body?JSON.stringify(body):undefined,cache:'no-store'});let v=await r.json();if(!r.ok)throw Object.assign(new Error(labels[v.error]||v.error||'服务不可用'),{status:r.status});return v}
function path(org,emp){return '/api/tenants/'+encodeURIComponent(org)+(emp?'/employees/'+encodeURIComponent(emp):'')}
function clear(){$('routingPage').hidden=true;$('routingPage').removeAttribute('href');renderHealthHistory(false);resetInstallHistory();resetFreezeReview();$('resourceWarning').replaceChildren();$('resourceWarning').hidden=true;tenant=null;current=null;dirty=false;$('form').reset();$('picks').replaceChildren();renderGroupStatus();$('editor').hidden=true;$('download').hidden=true;$('scope').textContent='';$('roster').replaceChildren();$('new').disabled=true}
function fail(e){if(e.status===401||e.status===404||e.status===403){++gen;clear()}msg(e.message,true)}
function waitingForDockerPairApproval(){return current?.docker?.pairing_mode==='targeted' && current?.delivery?.state==='authorized' && current?.activation==='unregistered'}
function resetInstallHistory(){const box=$('installHistory');box.replaceChildren();box.hidden=true}
function renderInstallHistory(){
 resetInstallHistory();if(!current?.revision||current.tenant!==tenant?.tenant.org)return;
 const d=current.delivery;if(!d)return;
 const box=$('installHistory');box.hidden=false;
 const line=(tag,value)=>{const node=document.createElement(tag);node.textContent=value;box.append(node)};
 line('h3','安装版本记录');
 if(d.record_state==='invalid')line('p','安装回执校验不一致，不能确认历史安装版本。');
 else if(d.last_confirmed){const r=d.last_confirmed;line('p',`上次核实安装：修订 ${r.revision} · 主机 ${r.host}`);line('code',`配置摘要：${r.digest}`)}
 else line('p','暂无已核实的安装回执。');
 if(d.pending_revision!=null){
  line('p',`修订 ${d.pending_revision} 的下发结果待核对，不能据旧回执判断当前安装版本。`);
  if(d.pending_revision<current.revision && writable() && !departing()){
   if(d.pending_check){const btn=document.createElement('button');btn.type='button';btn.id='checkHistoricalInstall';btn.disabled=busy||dirty;
    btn.textContent=`只读核对修订 ${d.pending_revision} 的安装结果`;btn.onclick=checkHistoricalInstall;box.append(btn);
   }else line('small','原派发绑定或操作条件无法核实，不能从此处核对旧版。');
  }
 }
 line('small','仅显示控制台留存的回执，不代表当前运行版本或在线状态。');
}
async function checkHistoricalInstall(){
 const ref=current?.delivery?.pending_check;if(!ref||!writable()||busy||dirty||departing())return;
 const token=++gen,org=tenant.tenant.org,id=current.employee,route=path(org,id);busy=true;controls();msg(`正在读取原目标修订 ${ref.revision} 的安装回执，不会重新安装。`);
 try{
  const ack=await api(route+'/install-check',{revision:ref.revision,digest:ref.digest});
  if(ack.state!=='config_installed'||ack.revision!==ref.revision||ack.digest!==ref.digest)throw Error('核对响应不匹配，请刷新原记录。');
  const fresh=await api(route);if(gen!==token)return;
  renderEmp(fresh);msg(`已核实原目标修订 ${ref.revision} 的安装回执；未重新安装或启用员工。`);
 }catch(e){if(gen===token)fail(e)}finally{busy=false;controls()}
}
function renderHealthHistory(installed){
 const box=$('healthHistory');box.replaceChildren();box.hidden=!installed;if(!installed)return;
 const stamp=current.last_heartbeat_check_at;
 if(typeof stamp!=='string'||!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$/.test(stamp)){box.textContent='本版尚无已核实的心跳记录。';return}
 const time=document.createElement('time');time.id='healthTime';time.dateTime=stamp;
 time.textContent=stamp.slice(0,19).replace('T',' ')+' UTC';time.title=stamp;
 box.append('本版上次核实心跳：',time,'（控制端核对时间，不代表当前在线）');
}
function rememberHealth(v){current.last_heartbeat_check_at=v.last_heartbeat_check_at;renderHealthHistory(true)}
function renderGroupStatus(){
 const box=$('groupStatus'),phase=$('groupConfigPhase'),list=$('groupStatusList');
 list.replaceChildren();phase.textContent='';box.hidden=true;
 const record=current?.group_status;
 if(!record||!tenant||current.tenant!==tenant.tenant.org||record.revision!==current.revision)return;
 box.hidden=false;
 if(dirty){phase.textContent='修改尚未保存；请保存后核对本版工作群。';return}
 if(!record.groups.length){phase.textContent='本版未配置工作群。';return}
 const labels={draft:'草稿',frozen:'已冻结，尚无本版安装回执',installation_confirmed:'本版工作群配置已核实安装'};
 phase.textContent=`修订 ${record.revision} · ${labels[record.configuration]||'配置安装状态未核实'}`;
 const names=new Map(tenant.directory.group.map(r=>[r.id,r.name]));
 for(const issue of resourceIssues())if(issue.field==='groups'&&issue.name)names.set(issue.id,issue.name);
 for(const g of record.groups){
  const row=document.createElement('li'),name=names.get(g.id),label=name&&name!==g.id?`${name}（${g.id}）`:g.id;
  const state={enabled:'已配置',disabled:'已配置，目录已停用',missing:'已配置，目录未登记'}[g.directory_state]||'目录状态未核实';
  row.textContent=`${label}：${state}；群内工作未验证`;list.append(row);
  if(current.can_check_membership===true && record.configuration==='installation_confirmed' && writable() && !departing() && g.directory_state==='enabled'){
   const check=document.createElement('button'),notice=document.createElement('span');check.type='button';check.dataset.group=g.id;check.textContent='核对是否在群';check.disabled=busy;notice.setAttribute('role','status');
   check.onclick=async()=>{
    if(!row.isConnected||dirty||busy||check.disabled)return;
    const snapshot=current,scope=tenant,token=gen,body={group:g.id,revision:snapshot.revision,digest:snapshot.digest};
    const same=()=>row.isConnected&&current===snapshot&&tenant===scope&&gen===token&&!dirty;
    notice.textContent=' 正在核对…';check.disabled=true;
    try{const v=await api(path(scope.tenant.org,snapshot.employee)+'/group-check',body);
     if(same())notice.textContent=(v.group===body.group&&v.revision===body.revision&&v.digest===body.digest&&v.membership==='confirmed')?' 本次核实在群（不代表可发言）':' 本次未核实';
    }catch(e){if(same()){notice.textContent=' 本次未核实';fail(e)}}finally{if(row.isConnected){check.disabled=false;if(!same())notice.textContent=''}}
   };row.append(' ',check,notice);
  }
 }
}
function deploymentControls(){
 const shown=!!current?.digest&&!dirty&&!resourceIssues().length, state=current?.delivery?.state||'not_authorized', obs=current?.delivery?.observed;
 $('delivery').hidden=!shown;$('pin').textContent=shown?'冻结配置摘要：'+current.digest:'';
 $('deliveryState').textContent=({not_authorized:'等待本机操作员登记此版本和 WSL 目标。',authorized:'WSL 已授权此版本；尚未安装。',pending_reconcile:'派发已登记，结果待核对；不会自动重装。',receipt_invalid:'当前安装回执未通过校验，不能确认部署成功。',config_installed:'上次核实：配置修订 '+(obs?.revision??'—')+' 已安装。IM 在线状态尚未核实。'})[state]||'状态未知。';
 const installed=shown && state==='config_installed' && obs?.target && obs.config_sha256===current.digest && obs.revision===current.revision && obs.target.tenant===tenant?.tenant.org && obs.target.workspace===tenant?.tenant.workspace && obs.target.employee===current.employee && obs.target.host===current.profile.host;
 renderHealthHistory(installed);
 const target=$('installedTarget');target.hidden=!installed;
 target.textContent=installed?`安装回执 · 企业 ${obs.target.tenant} / 工作区 ${obs.target.workspace} / 员工 ${obs.target.employee} / 主机 ${obs.target.host} / 实例 ${obs.target.instance} / 修订 ${obs.revision} / 配置摘要 ${obs.config_sha256}`:'';
 const dk=current?.docker;const isDocker=dk?.mode==='docker';
 $('dockerSeat').hidden=!shown||!isDocker;$('dockerFacts').textContent=isDocker?`镜像 ${dk.image_id} · 容器 ${dk.container_id??'尚未核实'} · 工作卷 ${dk.state_volume??'尚未核实'}${dk.replacement_state==='pending_reconcile'?' · 替换待运维核对':''}`:'';
 $('replaceContainer').hidden=!writable()||!isDocker;$('replaceContainer').disabled=busy||dirty||!writable()||!installed||departing()||!dk?.container_id||dk?.replacement_state!=='idle'||current?.activation!=='start_requested';
 if(shown&&state==='not_authorized' && tenant?.directory.host.some(h=>h.id===current.profile.host&&h.mode==='docker'))$('deliveryState').textContent='等待运维批准本版 Docker 镜像和本员工的独占资源。';
 if(shown&&isDocker&&state==='authorized')$('deliveryState').textContent=waitingForDockerPairApproval()?'Docker 席位已授权，等待运维批准定向配对。批准后刷新部署状态，再办理入职。':'Docker 席位和本版镜像已授权，尚未安装。';
 const unsupported=['groups','skills','plugins'].some(k=>current?.profile?.[k]?.length);
 const prepared=shown && writable() && !unsupported && !departing() && state==='authorized' && ['prepared','pair_available'].includes(current.activation);
 const pairPending=shown && current.activation==='pair_pending';
 $('pairCheck').hidden=!pairPending||!writable();$('pairCheck').disabled=busy||!pairPending;
 if(pairPending)$('deliveryState').textContent='配对已派发，设备和负责人私聊待核对。尚未启用员工。';
 if(prepared&&current.activation==='pair_available')$('deliveryState').textContent='本版已授权定向配对。确认入职后才会绑定专属设备和负责人私聊。';
 const trial=shown&&writable()&&current.trial_ready_to_prepare===true&&!unsupported&&state==='not_authorized';$('trialPrepare').hidden=!trial;$('trialPrepare').disabled=busy||!trial;
 $('onboard').hidden=!prepared;$('onboard').disabled=busy||!prepared;
 $('activate').hidden=!writable()||prepared;$('activate').disabled=!installed||busy||!writable()||current?.activation!=='available'||unsupported;
 $('checkIM').disabled=!installed||busy;$('imChat').hidden=true;$('imChat').removeAttribute('href');
 $('imStatus').textContent=installed?(unsupported?'当前启用入口仅支持负责人纯文本私聊。':current.activation==='unregistered'?'尚未登记本版员工设备和负责人私聊，请联系运维完成登记后刷新。':current.activation==='available'?'已登记设备和负责人私聊；启用后仍须核实心跳。':'已提交过启用请求，请核对当前在线状态，不要重复启用。'):'';
 $('reloadDelivery').disabled=!shown||busy;$('deploy').hidden=!writable()||waitingForDockerPairApproval()||pairPending||current?.activation==='pair_available';$('deploy').disabled=!shown||busy||$('deploy').hidden||!['authorized','pending_reconcile','config_installed'].includes(state);$('deploy').textContent=state==='authorized'?'签发并安装本版配置':'核对目标安装';
}
async function deliveryAction(apply){
 if(busy||dirty||!tenant||!current?.digest||(apply&&$('deploy').disabled))return;
 const route=path(tenant.tenant.org,current.employee), sha=current.digest, token=++gen;
 if(apply&&current.delivery?.state==='authorized'&&!confirm(`将修订 ${current.revision} 安装至 ${tenant.tenant.name} 的 ${current.profile.host} 席位？仅安装配置，不启动 IM 或模型。`))return;
 busy=true;controls();try{
  if(apply)await api(route+'/deploy',{digest:sha});const v=await api(route);if(gen===token){renderEmp(v);msg(apply?'目标已读回，配置版本核对一致。':'已刷新部署记录。')}
 }catch(e){if(gen===token){if(apply){try{renderEmp(await api(route))}catch{clear()}}fail(e)}}finally{busy=false;controls()}
}
$('pairCheck').onclick=async()=>{
 if(busy||dirty||!writable()||current?.activation!=='pair_pending'||departing())return;
 const token=++gen,route=path(tenant.tenant.org,current.employee),sha=current.digest;busy=true;controls();
 try{await api(route+'/pair-check',{digest:sha});const fresh=await api(route);if(token===gen){renderEmp(fresh);msg('已核实原配对回执，未安装、未启动。可继续办理入职。')}}
 catch(e){if(token===gen)fail(e)}finally{busy=false;controls()}
};
$('trialPrepare').onclick=async()=>{
 if(busy||dirty||!current?.trial_ready_to_prepare||!writable())return;
 const org=tenant.tenant.org,id=current.employee,pin=current.digest,route=path(org,id);
 if(!confirm(`批准 ${current.profile.name} 在 ${current.profile.host} 使用冻结修订 ${current.revision}？只登记本机试用，不启动员工。`))return;
 const token=++gen;busy=true;controls();try{await api(route+'/trial-prepare',{digest:pin});const v=await api(route);if(token===gen){renderEmp(v);msg('该版本已批准。请点击「办理入职」启动自己的员工。')}}catch(e){if(token===gen)fail(e)}finally{busy=false;controls()}
};
$('onboard').onclick=()=>startEmployee(true);
$('activate').onclick=()=>startEmployee(false);
async function startEmployee(install){
 if(!tenant||!current?.digest||dirty||busy||!writable()||departing()||!(install?['prepared','pair_available'].includes(current.activation):current.activation==='available'))return;
 if(install&&!confirm(`为 ${tenant.tenant.name} 的 ${current.profile.name}（${current.employee}）办理入职？\n主机：${current.profile.host}；负责人：${current.profile.owner}；配置修订：${current.revision}。\n${current.activation==='pair_available'?'将为本员工配对专属设备、绑定负责人私聊。':''}将签发安装并启用本版，待专属设备心跳核实后开放聊天。`))return;
 const token=++gen,route=path(tenant.tenant.org,current.employee),sha=current.digest;
 busy=true;controls();$('imStatus').textContent=install?'正在安装并核对本版配置，然后启用员工…':'正在向登记席位提交启用请求…';let accepted=false;
 try{
  const ack=await api(route+(install?'/onboard':'/activate'),{digest:sha});if(ack.digest!==sha||!['start_requested','pending_reconcile'].includes(ack.state))throw new Error('启动回执不匹配，请刷新状态，不要重发。');
  if(install){const fresh=await api(route);if(gen!==token||fresh.digest!==sha)return;renderEmp(fresh)}
  current.activation=ack.state;accepted=true;msg('已提交启用，正在等待员工心跳。');
 }catch(e){if(token===gen){try{renderEmp(await api(route))}catch{clear()}fail(e)}}finally{busy=false;controls()}
 if(!accepted)return;
 const valid=()=>token===gen&&current?.digest===sha&&!dirty;const end=Date.now()+35000;
 while(valid()&&Date.now()<end){
  $('imStatus').textContent='启动请求已受理，等待本版本的设备心跳…';
  try{const v=await api(route+'/presence/'+sha);if(!valid())return;if(v.chat_available===true&&v.im_online===true){rememberHealth(v);$('imStatus').textContent='已核实在线 · 修订 '+v.revision+' · 设备 '+v.computer;$('imChat').href=route+'/chat/'+sha;$('imChat').hidden=false;msg('员工已在线，可进入本企业 Cumora。');return}}
  catch(e){if(valid())fail(e);return}
  await new Promise(resolve=>setTimeout(resolve,850));
 }
 if(valid()){$('imStatus').textContent='尚未收到匹配的心跳。可核对在线状态，不会重复启动。';msg('启用结果待核对。')}
};
$('checkIM').onclick=async()=>{
 if(!tenant||!current?.digest||dirty||busy)return;const token=++gen,route=path(tenant.tenant.org,current.employee),sha=current.digest;
 $('checkIM').disabled=true;$('imChat').hidden=true;$('imChat').removeAttribute('href');$('imStatus').textContent='正在核对目标员工…';
 try{const v=await api(route+'/presence/'+sha);if(token!==gen||current?.digest!==sha||dirty)return;
  $('imStatus').textContent=v.chat_available?'已核实本版员工、设备和心跳。进入后使用本人的 Cumora 身份。':'当前未核实在线。请检查员工进程、设备分配及成员入口登记。';
  if(v.chat_available===true&&v.im_online===true){rememberHealth(v);$('imChat').href=route+'/chat/'+sha;$('imChat').hidden=false;}
 }catch(e){if(token===gen)fail(e)}finally{if(token===gen)$('checkIM').disabled=false;}
};
$('replaceContainer').onclick=async()=>{
 const dk=current?.docker;if(!dk?.container_id||$('replaceContainer').disabled||!writable()||busy||dirty)return;
 const route=path(tenant.tenant.org,current.employee),pin=current.digest,id=dk.container_id;
 if(!confirm(`替换 ${tenant.tenant.name} 的 ${current.profile.name}（${current.employee}）容器？\n主机 ${current.profile.host}，当前容器 ${id}。将停止旧实例，保留本员工工作卷和设备身份。`))return;
 const token=++gen;busy=true;controls();msg('正在替换指定容器…');
 try{const a=await api(route+'/replace-container',{digest:pin,container_id:id});if(a.digest!==pin||a.old_id!==id||a.container_id===id)throw new Error('替换回执不匹配');if(token===gen){renderEmp(await api(route));msg('容器已替换，请核对新实例的设备心跳。')}}
 catch(e){if(token===gen){try{renderEmp(await api(route))}catch{clear()}fail(e)}}finally{busy=false;controls()}
};
$('reloadDelivery').onclick=()=>deliveryAction(false);$('deploy').onclick=()=>deliveryAction(true);
const departureLabels={agent_stopped:'员工进程停止',device_revoked:'专属设备撤销',employee_departed:'IM 员工离职',history_preserved:'原房间历史保留',workspace_removed:'专属工作区清理',install_removed:'专属安装清理'};
function departing(){return ['pending_reconcile','departed'].includes(current?.departure?.state)}
function departureControls(){
 const d=current?.departure,p=d?.deployment,fenced=departing();$('departure').hidden=!p;
 $('departureFacts').textContent=p?`实际部署：${p.tenant} / ${p.employee} · 修订 ${p.revision} · ${p.host} · ${p.instance} · 设备 ${p.computer}`:'';
 $('departureState').textContent=d?.state==='departed'?'已离职：目标回执已核实。':fenced?'已封锁启用与工作台聊天入口。离职结果仍待核对。':'只影响该员工的部署，不清理企业聊天历史。';
 $('departureChecks').replaceChildren();if(fenced){for(const [k,label] of Object.entries(departureLabels)){const li=document.createElement('li');li.textContent=label+'：'+(d.checks[k]===true?'已核实':'未核实');$('departureChecks').append(li)}}
 const isDocker=d?.mode==='docker'||current?.docker?.mode==='docker';
 $('retire').hidden=isDocker||!p||!writable()||d.state!=='eligible';$('retireCheck').hidden=!p||!writable()||d.state!=='pending_reconcile'||(isDocker&&!d.request_id);$('retire').disabled=busy||dirty;$('retireCheck').disabled=busy;
 if(current?.docker?.replacement_state==='pending_reconcile'){$('fields').disabled=true;$('freeze').disabled=true;$('deploy').disabled=true;$('activate').disabled=true;}
 if(fenced){$('delivery').hidden=true;$('fields').disabled=true;$('freeze').disabled=true;}
}
async function departureAction(check){
 const d=current?.departure,p=d?.deployment;if(!p||busy||dirty||!writable()||d.state!==(check?'pending_reconcile':'eligible'))return;
 const isDocker=d.mode==='docker'||current?.docker?.mode==='docker';
 if(isDocker&&(!check||!d.request_id))return;
 if(!check&&!confirm(`确认办理 ${tenant.tenant.name} 的 ${current.profile.name}（${p.employee}）离职？\n实际修订 ${p.revision}，主机 ${p.host}，实例 ${p.instance}，设备 ${p.computer}。\n将停用该员工、撤销设备并清理其安装和工作区，保留企业聊天历史。`))return;
 const route=path(p.tenant,p.employee),token=++gen;busy=true;controls();msg(check?'正在读取原离职回执…':'正在办理离职，请勿重复提交。');
 try{const v=await api(route+(check?'/retire-check':'/retire'),check?(isDocker?{request_id:d.request_id}:{deployment:p}):{deployment:p,confirm:true});if(gen===token){current.departure=v;syncDepartureRow(current);msg(v.state==='departed'?'员工已离职，全部回执已核实。':'离职未全部核实；请只读核对原回执。')}}
 catch(e){if(gen===token){try{renderEmp(await api(route))}catch{clear()}fail(e)}}finally{busy=false;controls()}
}
$('retire').onclick=()=>departureAction(false);$('retireCheck').onclick=()=>departureAction(true);
const reviewFields={owner:'负责人',host:'目标主机',rules:'操作红线',groups:'工作群',skills:'技能',plugins:'DSH 插件',name:'显示名称',soul:'岗位人格',agent:'工作规范',memory:'初始记忆'};
function resetFreezeReview(){
 $('freezeReview').hidden=true;$('reviewSummary').textContent='';$('reviewList').replaceChildren();
}
function renderFreezeReview(){
 resetFreezeReview();if(!writable()||!current?.revision)return;
 const review=current.freeze_review;$('freezeReview').hidden=false;
 if(dirty){$('reviewSummary').textContent='有未保存改动，保存草稿后显示本次差异。';return}
 if(!review||review.revision!==current.revision){$('reviewSummary').textContent='未取得本修订的差异，请重新打开员工。';return}
 if(!review.base){$('reviewSummary').textContent=current.digest?'首次冻结，没有更早的冻结版本。':'首次冻结前，没有历史版本可比较；请复核上方已保存配置。';return}
 $('reviewSummary').textContent=`上次冻结修订 ${review.base.revision} → 修订 ${review.revision} · `+(review.changes.length?`${review.changes.length} 项变更`:'配置内容没有变化');
 const display=v=>Array.isArray(v)?(v.length?v.join('、'):'（无）'):(v||'（空）');
 for(const ch of review.changes){
  const li=document.createElement('li'),title=document.createElement('strong');title.textContent=reviewFields[ch.field];li.append(title);
  for(const [label,val] of [['原值',ch.before],['现值',ch.after]]){const row=document.createElement('div');row.textContent=label+'：'+display(val);li.append(row)}
  $('reviewList').append(li);
 }
}
function writable(){return tenant?.tenant.role==='admin'}
function controls(){let link=$('handoffLink');if(!link){link=document.createElement('a');link.id='handoffLink';link.textContent='管理换机';$('heading').after(link)}link.hidden=!(current?.handoff_available&&writable()&&!busy&&!dirty);if(link.hidden)link.removeAttribute('href');else link.href='/handoff?'+new URLSearchParams({org:tenant.tenant.org,employee:current.employee});renderGroupStatus();renderInstallHistory();renderFreezeReview();deploymentControls();const ok=writable();$('org').disabled=busy||!$('org').options.length;$('fields').disabled=busy||!ok;$('new').disabled=busy||!ok;$('freeze').disabled=busy||!ok||!current?.revision||current.freeze_review?.revision!==current.revision||dirty||!!current.digest||!!resourceIssues().length;$('download').hidden=!ok||!current?.digest||dirty||!!resourceIssues().length;$('bundle').hidden=$('download').hidden;if(!$('bundle').hidden)$('bundle').href=$('download').href+'/package';else $('bundle').removeAttribute('href');for(const b of $('roster').children)if(b.tagName==='BUTTON')b.disabled=busy;departureControls()}
function discard(){return !dirty||confirm('尚有未保存的配置。放弃改动并继续？')}
function resourceIssues(){return current?.unavailable_resources||[]}
function resourceOptions(field,kind,selected){
 const issues=resourceIssues().filter(x=>x.field===field),blocked=new Map(issues.map(x=>[x.id,x]));
 const result=tenant.directory[kind].filter(x=>!blocked.has(x.id));
 for(const id of selected){
  if(result.some(x=>x.id===id))continue;
  const issue=blocked.get(id);result.push({id,name:issue?.name||id,unavailable:issue?.state||'unavailable'});
 }
 return result;
}
function resourceLabel(item){
 const name=item.name===item.id?item.id:`${item.name} · ${item.id}`;
 if(!item.unavailable)return (item.mode==='docker'?'[Docker] ':'')+name;
 const state={disabled:'已停用',missing:'未登记',unavailable:'当前不可选'}[item.unavailable];return `${state} · ${name}`;
}
function resourceWarning(){
 const box=$('resourceWarning'),items=resourceIssues();box.replaceChildren();box.hidden=!items.length;if(box.hidden)return;
 const title=document.createElement('strong');title.textContent='档案中有不可用资源';box.append(title);
 const list=document.createElement('ul');for(const x of items){const li=document.createElement('li');li.textContent=`${reviewFields[x.field]}：${resourceLabel({...x,unavailable:x.state})}`;list.append(li)}box.append(list);
 const p=document.createElement('p');p.textContent=writable()?'可以保留原选择并保存草稿。冻结前请更换负责人、主机，或取消勾选不可用项并保存。':'原选择仅作记录，不代表仍可使用。';box.append(p);
}
function selectOpts(field,selected){
 const el=$(field);el.replaceChildren(new Option('请选择',''));
 for(const item of resourceOptions(field,field,selected?[selected]:[])){const opt=new Option(resourceLabel(item),item.id);opt.disabled=!!item.unavailable;el.add(opt)}
 el.value=selected||'';
}
function renderPicks(profile){
 const box=$('picks');box.replaceChildren();for(const [key,[kind,title]] of Object.entries(kinds)){
  const group=document.createElement('fieldset'),legend=document.createElement('legend');group.className='pick';legend.textContent=title;group.append(legend);
  const saved=profile[key]||[],items=resourceOptions(key,kind,saved);if(!items.length)group.append('本企业暂无登记');
  for(const item of items){const label=document.createElement('label'),input=document.createElement('input');input.type='checkbox';input.name=key;input.value=item.id;input.checked=saved.includes(item.id);
   if(item.unavailable)label.className='unavailablePick';label.append(input,item.unavailable?resourceLabel(item):item.name);group.append(label)}box.append(group);
 }
}
function selectedList(key){
 const checked=new Set(Array.from($('picks').querySelectorAll(`input[name="${key}"]:checked`),i=>i.value));
 const kept=(current.profile[key]||[]).filter(id=>checked.delete(id));return [...kept,...checked];
}
function renderEmp(v){current=v;syncDepartureRow(v);dirty=false;let p=v.profile; $('editor').hidden=false;$('heading').textContent=v.revision?'编辑员工 · '+p.name:'新建员工';$('emp').value=v.employee||'';$('emp').readOnly=!!v.revision;
 for(const id of ['name','soul','agent','memory','rules'])$(id).value=p[id]||'';for(const id of ['owner','host'])selectOpts(id,p[id]);renderPicks(p);resourceWarning();
 $('version').textContent=v.revision?'修订 '+v.revision+(v.digest?' · 入职配置已冻结':' · 已保存，尚未冻结'):'未保存';$('download').removeAttribute('href');if(v.digest)$('download').href=path(tenant.tenant.org,v.employee)+'/candidate/'+v.digest;controls()}
function syncDepartureRow(v){
 if(!v.departure||tenant?.tenant.org!==v.tenant)return;
 const r=tenant.employees.find(row=>row.id===v.employee);if(!r)return;
 const state=['pending_reconcile','departed'].includes(v.departure.state)?v.departure.state:'none';
 if(r.departure_state!==state){r.departure_state=state;roster()}
}
function roster(){const list=$('roster');list.replaceChildren();if(!tenant.employees.length)list.textContent='暂无员工。';for(const r of tenant.employees){const b=document.createElement('button');b.textContent=r.name+' · '+r.id+(r.departure_state==='departed'?'（已离职）':r.departure_state==='pending_reconcile'?'（离职待核对）':r.frozen?'（已冻结）':'（草稿）');b.onclick=async()=>{if(busy||!discard())return;const token=++gen;renderGroupStatus();try{const v=await api(path(tenant.tenant.org,r.id));if(gen===token)renderEmp(v)}catch(e){if(gen===token)fail(e)}};list.append(b)}}
async function choose(org){const token=++gen;clear();controls();try{let v=await api(path(org));if(token!==gen)return;tenant=v;$('routingPage').hidden=!writable();if(writable())$('routingPage').href='/group-routing?org='+encodeURIComponent(org);$('scope').textContent=`Cumora 工作区：${v.tenant.workspace}　·　${writable()?'企业管理员':'只读成员'}`;roster();controls();msg('已进入 '+v.tenant.name)}catch(e){if(token===gen)fail(e)}}
$('org').onchange=()=>{if(!discard()){$('org').value=tenant.tenant.org;return}choose($('org').value)};$('new').onclick=()=>{if(!discard())return;++gen;renderEmp({employee:'',revision:0,digest:null,profile:{}});$('emp').focus()};$('form').oninput=()=>{dirty=true;controls()};
async function mutate(freeze){if(busy||!tenant||!current)return;const token=++gen,org=tenant.tenant.org,id=$('emp').value;busy=true;controls();try{const route=path(org,id),revision=current.revision;if(freeze){await api(route+'/freeze',{revision})}else{let p={};for(const k of ['name','owner','host','soul','agent','memory','rules'])p[k]=$(k).value;for(const k of Object.keys(kinds))p[k]=selectedList(k);const remove_unavailable=resourceIssues().filter(x=>Array.isArray(p[x.field])?!p[x.field].includes(x.id):p[x.field]!==x.id).map(({field,id})=>({field,id}));await api(route,{revision,profile:p,...(remove_unavailable.length?{remove_unavailable}:{})})}const [t,v]=await Promise.all([api(path(org)),api(route)]);if(token!==gen)return;tenant=t;roster();renderEmp(v);msg(freeze?'入职配置已冻结，可下载。尚未部署。':'已保存到 '+t.tenant.name)}catch(e){if(token===gen)fail(e)}finally{busy=false;controls()}}
$('form').onsubmit=e=>{e.preventDefault();mutate(false)};$('freeze').onclick=()=>mutate(true);
(async()=>{try{const grant=location.hash.slice(1);if(grant){history.replaceState(null,'','/');await api('/api/session',{grant})}const v=await api('/api/tenants');$('actor').textContent=v.actor;$('org').replaceChildren(...v.tenants.map(t=>new Option(t.name+' · '+t.org,t.org)));if(v.tenants.length)await choose(v.tenants[0].org);else msg('本账号尚未获得已启用企业的管理或查看授权。')}catch(e){fail(e)}})();
