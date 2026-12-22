// node renderer.mjs <fresh v0.18.10 export>. Check every normalized source before writing.
import fs from 'node:fs'
import path from 'node:path'
import {createHash} from 'node:crypto'
const root = fs.realpathSync(process.argv[2])
if (path.basename(root).toLowerCase() === 'review-cumora-v01810') throw Error('Read-only reference')
const changes = new Map()
function transform(name, hash, edit) {
  const file = path.join(root,'src',name)
  const source = fs.readFileSync(file,'utf8').replaceAll('\r\n','\n')
  if (!fs.realpathSync(file).startsWith(root+path.sep) || createHash('sha256').update(source).digest('hex').slice(0,24)!==hash) throw Error('Expected clean Cumora 0.18.10: '+name)
  const lines = source.split('\n')
  // Inclusive upstream line ranges; only valid against the pinned digest above.
  const keep = (first,last=lines.length) => lines.slice(first-1,last).join('\n')
  changes.set(file, typeof edit==='string' ? edit : edit(keep))
}
transform('stores/auth.ts','c713e6915f0eea585aed529b',keep=>`// DE sessions are memory-only. Only the verified binding selects a company.
${keep(6,8)}
${keep(10,51)}
export const useAuth = create<AuthState>((set) => ({
  token:null, user:null, companies:[], activeCompanyId:null, ready:true,
  contextEpoch:0, serverCapabilities:null,
  setSession(token,user,activeCompanyId) {
    set(s=>({token,user,activeCompanyId,contextEpoch:s.contextEpoch+1}))
  },
  setMe(user,companies,activeCompanyId) { set({user,companies,activeCompanyId}) },
  setServerCapabilities(serverCapabilities) { set({serverCapabilities}) },
  setActiveCompany() { throw Error('DE binding required') },
  addCompany() { throw Error('DE binding required') },
  removeCompany() { return false },
  markReady() { set({ready:true}) },
  clear() {
    set(s=>({token:null,user:null,companies:[],activeCompanyId:null,serverCapabilities:null,contextEpoch:s.contextEpoch+1}))
    // Dispose all singleton message stores, queued work and sockets before another identity.
    location.reload()
  },
}))
${keep(200)}`)
transform('api/client.ts','2843ce343d94abc7f13ed615',keep=>`${keep(1,10)}
function resolveServerOrigin() {
  if (!window.deIM) return ''
  const origin = (window.deIM?.importProfile ? window.deIM.profile?.origin || '' : import.meta.env.VITE_CUMORA_API_BASE || '').replace(/\\/+$/, '')
  if (!/^https:\\/\\/[a-z0-9.-]+(:\\d+)?$|^http:\\/\\/127\\.0\\.0\\.1:\\d+$/i.test(origin)
      || /(^|\\.)cumora\\.ai$/i.test(new URL(origin).hostname.replace(/\\.$/, ''))) return ''
  return origin
}
${keep(42,44)}
export function getServerOrigin() { return SERVER_ORIGIN }
export function getPairingServerOrigin() { return SERVER_ORIGIN }
export function setServerOrigin(_origin:string|null) { throw Error('Fixed DE endpoint') }
${keep(82,86)}
export function getDevModeEnabled() { return false }
export function setDevModeEnabled(_enabled:boolean) { throw Error('Disabled') }
${keep(98,110)}
  // IM02/03 read-only surface. The gateway independently enforces authorization.
  if (!token || (init?.method ?? 'GET') !== 'GET' || !/^\\/(participants|conversations(?:\\/[^/?]+\\/messages)?|auth\\/me)(?:\\?|$)/.test(path)) throw new ApiError('Unavailable',403)
  const res = await fetch(API+path, {...init, headers, redirect:'error', cache:'no-store',credentials:'omit'})
  if ((res.status===401 || res.status===403) && getAuthToken()===token) useAuth.getState().clear()
${keep(120,1664)}
        redirect:'error', credentials:'omit',
${keep(1665,1667)}
      if ((r.status===401 || r.status===403) && token===getAuthToken()) return useAuth.getState().clear()
${keep(1668,1678)}
    if (getAuthToken()!==token || !ticket) return
${keep(1679)}`)
transform('components/AuthGate.tsx','799e90c54d8bf57edd9ff3bc',`import {useRef,useState,useEffect,type ReactNode} from 'react'
import {useAuth} from '@/stores/auth'
import {getServerOrigin,api,ws} from '@/api/client'
import {useApp} from '@/stores/app'

type Flow = {nonce:string;url?:string}
type Result = {pending:true} | {session:string}
declare global {
  interface Window { deIM?: {profile?:{name:string;origin:string};importProfile?(raw:string):Promise<string>;knowledge?(args:unknown):Promise<{bytes?:Uint8Array;error?:string;status?:string}>;cancel?():Promise<void>;start():Promise<Flow>;poll(nonce:string):Promise<Result>;logout(session:string):Promise<unknown>} }
}
async function post(op:string, body:object, session?:string) {
  const response = await fetch('/sso/'+op, {method:'POST',mode:'same-origin',redirect:'error',cache:'no-store',
    signal:AbortSignal.timeout(20000),headers:{'Content-Type':'application/json',...(session?{Authorization:'Bearer '+session}:{})},body:JSON.stringify(body)})
  const data = await response.json()
  if (!response.ok) throw Error(data.error)
  return data
}
function revoke(session:string) {
  return window.deIM ? window.deIM.logout(session) : post('logout',{},session)
}
export async function logout() {
  const session=useAuth.getState().token
  ws.close()
  useApp.getState().clearComposerDrafts()
  useAuth.setState({token:null,user:null})
  try { if(session) await revoke(session) }
  catch { alert('未能确认服务器已注销。即将清除本机会话。') }
  finally { useAuth.getState().clear() }
}
function authorization(raw:string) {
  const u=new URL(raw), q=u.searchParams
  const rules={client_id:'weyai-im-web',redirect_uri:location.origin+'/sso/callback',scope_hint:'organization',code_challenge_method:'S256',device_name:'DE-IM web'}
  if(u.origin!=='https://api.weytoken.com'||u.pathname!=='/client/authorize'||u.username||u.password||u.hash||q.size!==7||
     !Object.entries(rules).every(([k,v])=>q.get(k)===v)||!['state','code_challenge'].every(k=>/^[\\w-]{43}$/.test(q.get(k)||''))) throw Error('INVALID_URL')
  return u.href
}
export function AuthGate({children}:{children:ReactNode;unauthFallback?:ReactNode}) {
  const user=useAuth(s=>s.user)
  const [busy,setBusy]=useState(false)
  const [message,setMessage]=useState('')
  const active=useRef<AbortController|null>(null)
  useEffect(()=>()=>active.current?.abort(),[])
  async function login() {
    if(active.current) return
    const ctl=new AbortController()
    active.current=ctl
    const bridge=window.deIM
    ctl.signal.addEventListener('abort',()=>{void bridge?.cancel?.().catch(()=>{})},{once:true})
    const timer=setTimeout(()=>ctl.abort(),300000)
    let popup:Window|null=null, session=''
    setBusy(true);setMessage('请在浏览器中完成 WeyToken 授权')
    try {
      if(bridge ? !getServerOrigin() : !['http:','https:'].includes(location.protocol)) throw Error('CONFIG')
      if(!bridge) {
        popup=window.open('about:blank','_blank')
        if(!popup) throw Error('POPUP')
        popup.opener=null
        ctl.signal.addEventListener('abort',()=>popup?.close(),{once:true})
      }
      const flow:Flow=bridge ? await bridge.start() : await post('start',{client:'web'})
      ctl.signal.throwIfAborted()
      if(!flow.nonce || typeof flow.nonce!=='string') throw Error('FLOW')
      if(popup) popup.location.replace(authorization(flow.url||''))
      for(;;) {
        await new Promise(resolve=>setTimeout(resolve,1200))
        ctl.signal.throwIfAborted()
        const result:Result=bridge ? await bridge.poll(flow.nonce) : await post('poll',{nonce:flow.nonce})
        if('session' in result && typeof result.session==='string' && result.session) {session=result.session; break}
        if(!('pending' in result) || result.pending!==true) throw Error('INVALID')
      }
      ctl.signal.throwIfAborted()
      const res=await fetch(getServerOrigin()+'/api/auth/me',{headers:{Authorization:'Bearer '+session},redirect:'error',credentials:'omit',cache:'no-store',signal:ctl.signal})
      if(!res.ok) throw Error('NOT_BOUND')
      const me:Awaited<ReturnType<typeof api.authMe>>=await res.json()
      ctl.signal.throwIfAborted()
      if(!me.user?.id || !me.activeCompanyId || !Array.isArray(me.companies) || me.companies.length!==1 || me.companies[0].id!==me.activeCompanyId) throw Error('NOT_BOUND')
      useAuth.setState(s=>({token:session,user:me.user,companies:me.companies,activeCompanyId:me.activeCompanyId,contextEpoch:s.contextEpoch+1}))
      session=''
    } catch(err) {
      if(session) void revoke(session).catch(()=>{})
      if(active.current===ctl) setMessage(ctl.signal.aborted?'授权已超时，请重试': /CALLBACK_BUSY/.test(String(err))?'本机授权端口 18672 已被占用，请关闭占用该端口的旧版服务后重试。':/NOT_BOUND/.test(String(err))?'无法确认企业成员身份，请联系管理员':/POPUP/.test(String(err))?'请允许此站点打开授权窗口':/DENIED/.test(String(err))?'授权已拒绝':'登录未完成，请检查网络后重试')
    } finally {
      clearTimeout(timer)
      if(active.current===ctl) {active.current=null;setBusy(false)}
      popup?.close()
    }
  }
  if(user) return <>{children}</>
  return <main className="h-full grid place-items-center bg-cloud p-6 text-ink-900">
    <section className="max-w-sm w-full bg-paper rounded-2xl shadow-lg border border-ink-100 p-8">
      <div className="text-sm font-semibold text-skype-deep">WeyAi IM</div>
      <h1 className="text-2xl font-semibold mt-3">微元 · 数字员工</h1>
      <p role="status" className="my-6 text-sm text-ink-500">{message || '使用已绑定企业的 WeyToken 账号登录。'}</p>
      {window.deIM?.importProfile&&<div className="mb-5 text-sm">
        <p className="mb-2 break-all">{window.deIM.profile?window.deIM.profile.name+' · '+window.deIM.profile.origin:'首次使用，请导入管理员签发的企业配置。'}</p>
        <label className="cursor-pointer text-skype-deep">{window.deIM.profile?'切换企业配置':'导入企业配置'}
          <input type="file" aria-label="企业配置文件" className="hidden" disabled={busy} onChange={async e=>{
            const f=e.currentTarget.files?.[0];e.currentTarget.value='';if(!f)return
            setBusy(true);setMessage('正在验证配置与服务器…')
            try{
              const result=f.size<=8192?await window.deIM?.importProfile?.(await f.text()):'invalid'
              if(result!=='saved')setMessage(result==='unavailable'?'无法验证服务器连接或证书，原配置未更改。':'配置签名无效或已过期，请联系管理员。')
            }catch{setMessage('企业配置导入失败，请重试。')}finally{setBusy(false)}
          }}/>
        </label>
      </div>}
      {window.deIM?.importProfile&&!window.deIM.profile?null:busy ? <button className="w-full rounded-lg py-3 border" onClick={()=>{active.current?.abort();active.current=null;setBusy(false);setMessage('已取消授权')}}>取消登录</button>
        : <button className="w-full rounded-lg py-3 bg-skype-deep text-white font-semibold" onClick={login}>使用 WeyToken 登录</button>}
    </section>
  </main>
}
`)
transform('App.tsx','3ec57f706395926e2e7733db',`import {useEffect} from 'react'
import {useIsMobile} from '@/lib/utils'
import {bootMessagesStream} from '@/stores/messages'
import {bootParticipants,useParticipants} from '@/stores/participants'
import {bootConversations} from '@/stores/conversations'
import {DesktopApp} from '@/desktop/DesktopApp'
import {MobileApp} from '@/mobile/MobileApp'
import {AuthGate} from '@/components/AuthGate'
import {ErrorBoundary} from '@/components/ErrorBoundary'
function Workspace(){
  const mobile=useIsMobile()
  useEffect(()=>{
    bootMessagesStream();bootParticipants();bootConversations()
    // A socket can remain OPEN locally after the network lost its route.
    const online=()=>ws.reconnect()
    window.addEventListener('online',online)
    return ()=>window.removeEventListener('online',online)
  },[])
  return mobile?<MobileApp/>:<DesktopApp/>
}
export function App(){
  return <ErrorBoundary><AuthGate><Workspace/></AuthGate></ErrorBoundary>
}
`)
transform('stores/participants.ts','1bbad6e68bdd8c7a0d37c5ab',keep=>keep(1).replaceAll('role: p.role ?? undefined,', 'role: p.role ?? undefined, ...{department:(p as {department?:string}).department,serviceAccess:(p as {serviceAccess?:string}).serviceAccess,runtimeState:(p as {runtimeState?:string}).runtimeState},'))
transform('desktop/Rail.tsx','c6bf0c09cb771fce7d2b47fb',`import {useState,type ReactNode} from 'react'
import {useParticipants} from '@/stores/participants'
import {useAuth} from '@/stores/auth'
import {useApp} from '@/stores/app'
import {useConversations} from '@/stores/conversations'
import {logout} from '@/components/AuthGate'
import {http as deHttp} from '@/api/client'
const tabs=['消息','通讯录','知识库','我的'] as const
export function Rail({children,mobile=false}:{children:ReactNode;mobile?:boolean}) {
  const [tab,select]=useState<typeof tabs[number]>('消息')
  const {byId,loaded}=useParticipants()
  const {user,companies}=useAuth()
  const list=useConversations(s=>s.list)
  const [search,setSearch]=useState(''),[opening,setOpening]=useState(''),[error,setError]=useState('')
  const runtime=(p:typeof byId[string])=>(p as {runtimeState?:string}).runtimeState||'unknown'
  const stateLabel:Record<string,string>={running:'在线',paused:'已暂停',offline:'离线',pending:'准备中',unknown:'状态待确认'}
  const access=(p:typeof byId[string])=>(p as {serviceAccess?:string}).serviceAccess
  const dept=(p:typeof byId[string])=>p.kind==='agent'?'数字员工':(p as {department?:string}).department||'未分部门'
  const people=Object.values(byId).filter(p=>p.id!==user?.id && !p.departedAt && (p.name+' '+dept(p)).toLowerCase().includes(search.trim().toLowerCase())).sort((a,b)=>dept(a).localeCompare(dept(b),'zh')||a.name.localeCompare(b.name,'zh'))
  useEffect(()=>{
    if(loaded&&Object.values(byId).some(p=>p.kind==='agent'&&!p.departedAt&&access(p)==='direct'&&!useConversations.getState().list.some(c=>c.kind==='direct'&&c.members.includes(p.id))))void useConversations.getState().reload()
  },[byId,loaded,tab])
  async function openChat(id:string,existing?:string,agent=false){
    if(opening)return
    const before=useAuth.getState();setOpening(id);setError('')
    try{
      if(agent&&!existing)await useConversations.getState().reload()
      const room=agent?useConversations.getState().list.find(c=>c.kind==='direct'&&c.members.includes(id))?.id:existing||(await deHttp<{id:string}>('/conversations/direct',{method:'POST',body:JSON.stringify({otherId:id})})).id
      if(!agent&&!existing)await useConversations.getState().reload()
      const current=useAuth.getState()
      if(current.user?.id!==before.user?.id||current.activeCompanyId!==before.activeCompanyId||current.token!==before.token)return
      if(!room){setError('暂未同步到该员工的私聊，请稍后点击「查看会话」重试。');return}
      if(!useConversations.getState().list.some(c=>c.id===room&&c.kind==='direct'&&c.members.includes(id)))throw Error('STALE')
      useApp.getState().selectConversation(room);select('消息')
    }catch{setError('未能打开私聊，请刷新通讯录并确认对方仍在职。')}
    finally{setOpening('')}
  }
  return <div className="h-[100dvh] flex flex-col bg-paper text-ink-900">
    <header className="h-11 shrink-0 grid place-items-center text-sm border-b border-ink-100" style={{WebkitAppRegion:'drag'} as React.CSSProperties}>{companies[0]?.name}</header>
    <div className={'flex flex-1 min-h-0 '+(mobile?'flex-col-reverse':'')}>
      <nav aria-label="主导航" className={'flex shrink-0 gap-1 bg-cloud p-2 '+(mobile?'':'flex-col w-20')}>
        {tabs.map(t=><button key={t} aria-current={t===tab?'page':undefined} onClick={()=>select(t)} className={'py-3 text-sm rounded-lg '+(mobile?'flex-1 ':'')+(tab===t?'bg-paper shadow-sm text-skype-deep font-bold':'text-ink-500')}>{t}</button>)}
      </nav>
      <div className="flex-1 min-w-0 min-h-0 overflow-auto">
        {tab==='消息'?children:<section className="max-w-2xl mx-auto p-6">
          <h1 className="mb-6 text-xl font-semibold">{tab}</h1>
          {tab==='知识库'?<p>暂无已授权的知识库</p>:tab==='我的'?<><p>{user?.name}</p><p className="text-sm text-ink-500">{companies[0]?.name}</p><button className="mt-8 rounded-lg border px-4 py-2" onClick={logout}>退出登录</button></>:!loaded?'正在加载通讯录…':<><input aria-label="搜索同事或部门" className="w-full rounded-lg border p-3" placeholder="搜索姓名或部门" value={search} onChange={e=>setSearch(e.target.value)}/>{error&&<p role="alert">{error}</p>}{!people.length?'暂无匹配联系人':people.map((p,i)=>{
            const direct=list.find(c=>c.kind==='direct'&&c.members.includes(p.id))
            const restricted=p.kind==='agent'&&(access(p)==='group'||access(p)==='none')
            return <div key={p.id}>{(!i||dept(people[i-1])!==dept(p))&&<h2 className="mt-5 text-sm text-ink-500">{dept(p)}</h2>}<div className="flex items-center border-b py-4 gap-3"><span>{p.name}</span>{p.kind==='agent'&&<><span>{p.role}</span><small className={runtime(p)==='running'?'text-emerald-700':'text-ink-500'}>{stateLabel[runtime(p)]||'状态待确认'}</small></>}{restricted?<span className="ml-auto text-sm text-ink-500">{access(p)==='group'?'仅群聊服务':'暂无权限'}</span>:(direct||p.kind==='agent'||(enabled&&p.kind==='human'))&&<button disabled={!!opening} className="ml-auto text-skype-deep" onClick={()=>openChat(p.id,direct?.id,p.kind==='agent')}>{opening===p.id?'打开中…':direct||p.kind==='agent'?'查看会话':'发起私聊'}</button>}</div></div>
          })}</>}
        </section>}
      </div>
    </div>
  </div>
}
`)
transform('desktop/DesktopApp.tsx','b4d2e615e035a87f5979aa2a',`import {Rail} from './Rail'
import {ConversationsPane} from './ConversationsPane'
import {ChatPane} from './ChatPane'
import {useResizableWidth} from '@/lib/useResizableWidth'
export function DesktopApp() {
  const {width,onResizeStart}=useResizableWidth('sidebar:conversations',320,{min:240,max:520})
  return <Rail><div className="grid h-full overflow-hidden" style={{gridTemplateColumns:width+'px minmax(0,1fr)'}}>
    <ConversationsPane onResizeStart={onResizeStart}/><ChatPane/>
  </div></Rail>
}
`)
transform('mobile/MobileApp.tsx','a5c27220d56138c4347a7375',`import {Rail} from '@/desktop/Rail'
import {MobileChatList} from './MobileChatList'
import {MobileChat} from './MobileChat'
import {useApp} from '@/stores/app'
export function MobileApp() {
  const chat=useApp(s=>s.mobileStack==='chat' && !!s.selectedConversationId)
  return <Rail mobile>{chat?<MobileChat/>:<MobileChatList/>}</Rail>
}
`)
// Remove project fetches, compose/mail actions, unrelated filter chips and meeting menus.
transform('desktop/ConversationsPane.tsx','c7e03f14b870fdffd3a28793',keep=>[
  keep(1,711),keep(717,869),keep(893,938).replace("{t('convo.searchPlaceholder')}",'"搜索会话与消息"').replace('⌘K','Ctrl+K'),keep(939)
    .replace('openContextMenu(c, e)','e.preventDefault()')
    .replace('staticFilters.map(',"staticFilters.filter(f=>f!=='Email' && f!=='Whispers').map(")
].join('\n'))
transform('mobile/MobileChatList.tsx','3efff654eb4a2755e308a18f',keep=>[
  keep(1,513).replace("['All', 'Agents', 'Whispers', 'Humans']","['All', 'Agents', 'Humans']"),keep(515,515),'消息',
  keep(517,609).replace('setActionFor({ c, coords })','select(c.id)'),
  keep(611,615).replace('setActionFor({ c, coords })','select(c.id)'),keep(617)
].join('\n'))
transform('desktop/ChatPane.tsx','a88263097db11cfe916692e4',keep=>[
  keep(1,358),keep(374,1244).replace('updateSlash(value, caret)','/* DE: no slash commands */'),keep(1245,1247),'            aria-label="选择附件"',keep(1253,1418).replace("title={t('chat.attachFile')}",'title="选择附件（单个文件，所有类型）"'),'function EmptyConversationState(){return <main className="grid place-items-center text-ink-500">选择会话查看消息</main>}',keep(1722,1979),
  '<header className="p-4 font-semibold border-b border-ink-100">{c?.title}</header>',keep(1986,2131),keep(2133)
].join('\n'))
transform('mobile/MobileChat.tsx','62a7ff2620dce669c2145a72',keep=>[
  keep(1,574),'<h1 className="truncate font-semibold">{c.title}</h1>',keep(647,721),keep(985)
].join('\n'))
// IM04: original Cumora lazy history, optimistic send and dedup; no unrelated POST routes.
function update(file,from,to){
 const p=path.join(root,'src',file),s=changes.get(p)
 if(!s||s.split(from).length!==2)throw Error('Renderer drift: '+file+' '+from.slice(0,45))
 changes.set(p,s.replace(from,()=>to))
}
update('App.tsx',"import {bootMessagesStream}","import {useApp} from '@/stores/app'\nimport {bootMessagesStream,useMessages}")
update('App.tsx','  const mobile=useIsMobile()',`  const mobile=useIsMobile()
  const convoId=useApp(s=>s.selectedConversationId)
  useEffect(()=>{if(convoId) void useMessages.getState().loadConversation(convoId)},[convoId])`)
update('stores/auth.ts','interface AuthState {','interface AuthState {\n  readOnly?: boolean')
update('components/AuthGate.tsx','token:session,user:me.user','token:session,readOnly:(me as {readonly?:boolean}).readonly!==false,user:me.user')
update('api/client.ts',"if (!token || (init?.method ?? 'GET') !== 'GET' ||",String.raw`const write=init?.method==='POST' && useAuth.getState().readOnly===false && (path==='/conversations'||path==='/conversations/direct'||/^\/conversations\/[\w.-]+\/(messages|read|members|uploads(?:\/[a-f0-9]{32})?)$/.test(path))
  if (!token || (!write && ((init?.method ?? 'GET') !== 'GET' ||`)
update('api/client.ts',".test(path)) throw new ApiError('Unavailable',403)",".test(path)))) throw new ApiError('Unavailable',403)")
update('desktop/ChatPane.tsx','export function ChatPane() {',`import {useAuth as useDEAuth} from '@/stores/auth'
export function ChatPane() {
  const deReadonly=useDEAuth(s=>s.readOnly!==false)
  const selectedRoom=useApp(s=>s.selectedConversationId)
  const retired=useConversations(s=>(s.list.find(x=>x.id===selectedRoom) as {retired?:boolean}|undefined)?.retired)`)
update('desktop/ChatPane.tsx','<ScrollToLatestButton visible={!atBottom} onClick={scrollToLatest} />\n      </div>\n    </main>',`<ScrollToLatestButton visible={!atBottom} onClick={scrollToLatest} />
      </div>
      {retired?<p role="status" className="text-center p-4 bg-cloud text-ink-500">员工已离职，此会话仅供查阅</p>:!deReadonly && <Composer convoId={convoId} typingNames={typingAgents.map(a=>a.name)}/>}
    </main>`)
// A chat attachment is only readable through a current room membership.
transform('components/Message.tsx','f0fd1dc5a94225ee9c37485d',keep=>[keep(1,1059),`import {http as deRequest} from '@/api/client'
import {useConversations as useDERooms} from '@/stores/conversations'
import {useAuth as useDEIdentity} from '@/stores/auth'
import {readFileParts} from '@/lib/chat-files'
function AttachmentCard({ msg }: { msg: Message }) {
  const rooms=useDERooms(s=>s.list),people=useParticipants(s=>s.byId),readonly=useDEIdentity(s=>s.readOnly!==false)
  const allowed=!readonly&&!people[msg.authorId]?.departedAt&&!!msg.quotedMessageId&&people[msg.authorId]?.kind==='agent'&&rooms.some(c=>c.id===msg.conversationId&&c.kind==='direct')
  const targets=rooms.filter(c=>c.id!==msg.conversationId&&!(c as {retired?:boolean}).retired&&c.kind==='direct'&&c.members.some(id=>people[id]?.kind==='agent'))
  const [dest,choose]=useState(''),[task,editTask]=useState(''),[request,setRequest]=useState('')
  const [locked,lock]=useState(false)
  async function share(){
    if(!request||!dest||!task.trim()||active)return
    setActive(true);setIssue('');lock(true)
    try{
      await deRequest('/conversations/'+encodeURIComponent(dest)+'/messages',{method:'POST',body:JSON.stringify({clientId:request,body:task.trim(),share:{room:msg.conversationId,mid:msg.id,index:0}})})
      setRequest('');choose('');editTask('');lock(false);useApp.getState().selectConversation(dest)
    }catch{setIssue('转交未确认，请检查接收方会话。重试将沿用本次请求。')}
    finally{setActive(false)}
  }
  const [issue,setIssue]=useState('')
  const [active,setActive]=useState(false)
  const [preview,show]=useState<string|null>(null)
  function readable(a:NonNullable<Message['attachments']>[number]) {
    return /[.](txt|md|csv|tsv)$/i.test(a.name)&&(!a.mime||['text/plain','text/csv','text/markdown','text/tab-separated-values'].includes(a.mime))&&(a.size??0)<=524288
  }
  async function save(index:number,view=false) {
    setActive(true);setIssue('')
    try {
      const path='/conversations/'+encodeURIComponent(msg.conversationId)+'/messages/'+encodeURIComponent(msg.id)+'/files/'+index
      const a=msg.attachments?.[index],epoch=useDEIdentity.getState().contextEpoch
      if(!a)throw Error('FILE_MISMATCH')
      const blob=await readFileParts(path,a.name,a.size)
      if(epoch!==useDEIdentity.getState().contextEpoch)throw Error('FILE_MISMATCH')
      if(view){
        const data=new Uint8Array(await blob.arrayBuffer())
        show(null)
        try{
          if(!readable(a)||data.length>524288||data.includes(0))throw Error('NOT_TEXT')
          show(new TextDecoder('utf-8',{fatal:true}).decode(data))
        }catch{setIssue('此文件不支持文本预览，请下载后查看。')}
        return
      }
      const href=URL.createObjectURL(blob)
      const link=document.createElement('a');link.href=href;link.download=a.name;link.click()
      setTimeout(()=>URL.revokeObjectURL(href),60000)
    }catch{setIssue('文件读取失败，请检查会话权限或文件状态。')}finally{setActive(false)}
  }
  return <section className="mt-2 flex flex-col gap-2">{msg.attachments?.map((a,index)=><div key={index}><button type="button" disabled={active} className="p-3 rounded-lg bg-cloud border border-ink-100 text-ink-900 text-left" onClick={()=>void save(index)}>下载 · {a.name}</button>{readable(a)&&<button className="ml-3 text-sm text-skype-deep" disabled={active} onClick={()=>void save(index,true)}>预览</button>}{allowed&&index===0&&targets.length>0&&readable(a)&&/[.](txt|md)$/i.test(a.name)&&!request&&<button className="ml-3 text-sm text-skype-deep" onClick={()=>setRequest('share-'+crypto.randomUUID())}>转交副本</button>}</div>)}
  {request&&<section aria-label="授权转交" className="p-3 bg-cloud rounded-lg text-ink-900 flex flex-col gap-3">
    <p>仅转交此文件的副本，不共享原私聊或工作区。接收方可能产生模型费用。</p>
    <select aria-label="接收员工" value={dest} disabled={locked} onChange={e=>choose(e.target.value)}><option value="">选择接收员工</option>{targets.map(c=><option key={c.id} value={c.id}>{c.title}</option>)}</select>
    <textarea aria-label="处理要求" value={task} disabled={locked} onChange={e=>editTask(e.target.value)} maxLength={1000}/>
    <div className="flex justify-end gap-4"><button disabled={active} onClick={()=>{setRequest('');choose('');editTask('');lock(false);setIssue('')}}>取消</button><button disabled={!dest||!task.trim()||active} onClick={()=>void share()}>{locked?'重试转交':'确认授权并转交'}</button></div>
  </section>}{preview!==null&&<div className="p-3 rounded-lg bg-cloud"><button onClick={()=>show(null)}>关闭预览</button><pre className="max-h-60 overflow-auto whitespace-pre-wrap break-all">{preview}</pre></div>}{issue&&<small role="alert">{issue}</small>}</section>
}`,keep(1075)].join('\n'))
update('api/client.ts',"if (!token || (!write &&",String.raw`const download=(init?.method??'GET')==='GET' && /^\/conversations\/[\w.-]+\/messages\/[\w.-]+\/files\/\d{1,2}(?:\?offset=\d+)?$/.test(path)
  const search=(init?.method??'GET')==='GET'&&path.startsWith('/search?q=')
  if (!token || (!search && !download && !write &&`)
// Mark only an actually visible conversation. A read on another device is
// an invalidation, not permission to clear a newer local unread message.
update('api/client.ts','export type WsEvent =',`export type WsEvent =
  | { type: 'de.removed';conversationId:string } | { type: 'de.rooms' } | { type: 'de.read'; conversationId:string }`)
update('App.tsx',"import {useEffect} from 'react'",`import {useEffect,useState} from 'react'
import {useConversations} from '@/stores/conversations'
import {useAuth} from '@/stores/auth'
import {api,ws} from '@/api/client'
import {isWatchingConversation} from '@/lib/watching'
import {isWindowAttentive,subscribeWindowAttention} from '@/lib/windowAttention'`)
update('App.tsx','  const mobile=useIsMobile()',`  const mobile=useIsMobile()
  const view=useApp(s=>s.view),mobileStack=useApp(s=>s.mobileStack)
  const [attentive,attention]=useState(()=>isWindowAttentive())
  const readOnly=useAuth(s=>s.readOnly!==false)
  useEffect(()=>subscribeWindowAttention(attention),[])
  useEffect(()=>ws.on(event=>{
    if(event.type==='de.removed'){
      const id=event.conversationId
      if(useApp.getState().selectedConversationId===id)useApp.getState().selectConversation(null)
      useConversations.setState(s=>({list:s.list.filter(c=>c.id!==id)}))
      useMessages.setState(s=>{const byConvo={...s.byConvo},loaded=new Set(s.loaded);delete byConvo[id];loaded.delete(id);return {byConvo,loaded}})
      return
    }
    if(event.type==='de.rooms')void useParticipants.getState().refresh()
    if(event.type==='de.read'||event.type==='de.rooms')void useConversations.getState().reload()
  }),[])`)
update('App.tsx','  useEffect(()=>{if(convoId)',`  const unread=useConversations(s=>s.list.find(x=>x.id===convoId)?.unread)
  const loaded=useMessages(s=>!!convoId&&s.loaded.has(convoId))
  useEffect(()=>{
    if(!convoId||readOnly||!loaded||!unread||!isWatchingConversation({conversationId:convoId,selectedConversationId:convoId,view,mobileStack,attentive}))return
    void api.markRead(convoId).catch(()=>{})
  },[convoId,readOnly,loaded,unread,view,mobileStack,attentive])
  useEffect(()=>{if(convoId)`)
update('desktop/Rail.tsx',"const [tab,select]=useState<typeof tabs[number]>('消息')",`const [tab,setTab]=useState<typeof tabs[number]>('消息')
  function select(next:typeof tabs[number]){
    useApp.getState().setView(next==='消息'?'conversations':'me')
    setTab(next)
  }`)
transform('components/GroupCreator.tsx','7490d46d89a7b5ef8885e7a0',keep=>[
  keep(1,40).replace(', type ApiProject',''),
  keep(43,51).replace("if (e.key === 'Escape')", "if (!busy && e.key === 'Escape')").replace('[onClose]', '[onClose,busy]'),
  keep(58,80),"    if (picked.size<1) {setErr('请至少选择一名同事');return}",
  keep(82,111).replace(', projectId }',' }').replace('onClick={onClose}','onClick={()=>{if(!busy)onClose()}}').replace('<div\n      className=', '<div role="dialog" aria-label="发起群聊"\n      className='),
  keep(112,137).replace("{t('group.title')}",'发起群聊').replace("{t('group.intro')}",'选择同事或数字员工，创建人自动加入。').replace('type="text"','type="text" aria-label="群名称"'),
  keep(178,245).replace("{t('group.cancelBtn')}",'取消'),
  "          >{busy?'创建中…':'创建群聊'}</button>",keep(247)
].join('\n'))
update('desktop/Rail.tsx','const tabs=',`import {GroupCreator} from '@/components/GroupCreator'
const tabs=`)
update('desktop/Rail.tsx','  const {byId,loaded}',`  const [creating,setCreating]=useState(false)
  const enabled=useAuth(s=>s.readOnly===false)
  const {byId,loaded}`)
update('desktop/Rail.tsx','      </nav>',`        {enabled&&<button className="py-3 text-sm text-skype-deep" onClick={()=>setCreating(true)}>发起群聊</button>}
      </nav>
      {creating&&<GroupCreator onClose={()=>{setCreating(false);select('消息')}}/>}`)
// Chinese relay clauses: 接力：@Lin …；@Xia … . Keep email boundaries intact.
update('desktop/ChatPane.tsx',String.raw`if (before && !/\s/.test(before) && !followsMentionChip)`,String.raw`if (before && !/[\s；;：]/.test(before) && !followsMentionChip)`)
update('desktop/ChatPane.tsx','{mention && filteredMentions.length > 0 && (\n            <div','{mention && filteredMentions.length > 0 && (\n            <div data-de-mentions="true"')
transform('stores/conversations.ts','50ed35a76d2f9e840dcd8f2f',keep=>keep(1).replace('    members: c.members,',`    members: c.members,
    ...{retired:(c as {retired?:boolean}).retired===true,canInviteMembers:(c as ApiConversation & {canInviteMembers?:boolean}).canInviteMembers===true,canManageMembers:(c as ApiConversation & {canManageMembers?:boolean}).canManageMembers===true},`))
update('desktop/ChatPane.tsx','export function ChatPane() {',`import {http as deHttp} from '@/api/client'
function MemberControls({room,members,manager}:{room:string;members:string[];manager:boolean}){
 const dialog=useRef<HTMLDialogElement>(null)
 const people=useParticipants(s=>s.byId),me=useDEAuth(s=>s.user?.id)
 const [busy,setBusy]=useState(false),[error,setError]=useState(''),[remove,setRemove]=useState('')
 async function commit(id:string,action:'invite'|'remove'){
   if(busy)return
   setBusy(true);setError('')
   try{
     const result=await deHttp<{members:string[]}>('/conversations/'+encodeURIComponent(room)+'/members',{method:'POST',body:JSON.stringify({id,action})})
     if(result.members.includes(id)!==(action==='invite'))throw Error('ROSTER')
     useConversations.setState(s=>({list:s.list.map(c=>c.id===room?{...c,members:result.members}:c)}))
     setRemove('')
   }catch{setError('未能确认成员变更，请刷新群成员列表后再试。')}
   finally{setBusy(false)}
 }
 return <><button className="float-right text-sm text-skype-deep" onClick={()=>{setRemove('');setError('');dialog.current?.showModal()}}>群成员</button>
 <dialog aria-label="管理群成员" ref={dialog} className="m-auto rounded-xl w-[420px] max-h-[80vh] bg-paper p-5 text-ink-900 backdrop:bg-black/30">
 <div className="flex justify-between"><h2>群成员 · {members.length}</h2><button onClick={()=>dialog.current?.close()}>关闭</button></div>
 <p className="text-sm my-3 font-normal">邀请后可查看群历史。移除后将失去该群访问权限。</p>
 {Object.values(people).filter(p=>!p.departedAt&&p.id!==me).map(p=><div key={p.id} className="flex gap-2 items-center py-3 border-b border-ink-100">
 <span className="flex-1">{p.name}</span>
 {!members.includes(p.id)?<button disabled={busy} onClick={()=>commit(p.id,'invite')}>邀请</button>:!manager?<span>已加入</span>:remove===p.id?<><button disabled={busy} onClick={()=>setRemove('')}>取消</button><button className="text-red-600" disabled={busy} onClick={()=>commit(p.id,'remove')}>确认移除</button></>:<button disabled={busy} onClick={()=>setRemove(p.id)}>移除</button>}
 </div>)}<p role="alert">{error}</p></dialog></>
}
export function ChatPane() {`)
update('desktop/ChatPane.tsx','{c?.title}</header>',`{c?.title}{c && !deReadonly && (c as {canInviteMembers?:boolean}).canInviteMembers && <MemberControls manager={(c as {canManageMembers?:boolean}).canManageMembers===true} key={c.id} room={c.id} members={c.members}/>}</header>`)
// DE chat has one non-empty file per message; no upstream MIME or byte quota.
transform('../shared/attachments.ts','2acaa317b23c69661b525bc1',keep=>keep(1).replaceAll('25 * 1024 * 1024','Number.POSITIVE_INFINITY'))
transform('lib/composerAttachments.ts','14b15c8c308aebfc6d6b3526',keep=>[
  keep(1,1),keep(3,4),keep(6,18),'  readonly progress?: number',keep(19,82),
  "  if(current.length+incoming.length>1)return {ok:false,error:'每条消息只能附带一个文件'}",
  "  if(incoming.some(item=>!item.size))return {ok:false,error:'请选择非空文件'}",keep(94)
].join('\n'))
fs.copyFileSync(new URL('./chat-files.ts',import.meta.url),path.join(root,'src/lib/chat-files.ts'))
update('desktop/ChatPane.tsx','  const upload = async',`  const controllers=useRef(new Map<string,AbortController>())
  useEffect(()=>{const pending=controllers.current;return ()=>pending.forEach(c=>c.abort())},[])
  const upload = async`)
update('desktop/ChatPane.tsx','    if (!item.file) return',`    if (!item.file) return
    const controller=new AbortController()
    controllers.current.set(item.id,controller)`)
update('desktop/ChatPane.tsx',"import {useAuth as useDEAuth}","import {prepareFile} from '@/lib/chat-files'\nimport {useAuth as useDEAuth}")
update('desktop/ChatPane.tsx','const uploaded = await api.uploadFile(item.file)',`const uploaded=await prepareFile(convoId,item.file,progress=>{
        setAttachmentsByScope(prev=>({...prev,[targetScope]:(prev[targetScope]??[]).map(row=>row.id===item.id?{...row,progress}:row)}))
      },controller.signal)`)
update('desktop/ChatPane.tsx','    }\n  }\n\n  const addFiles =',`    } finally { controllers.current.delete(item.id) }
  }

  const addFiles =`)
update('desktop/ChatPane.tsx','  const removeAttachment = (id: string) => {',`  const removeAttachment = (id: string) => {
    controllers.current.get(id)?.abort()`)
update('desktop/ChatPane.tsx','        <ComposerAttachments items={attachments}',`        {uploading&&<small role="status" className="px-3">上传中 {attachments[0]?.progress??0}%</small>}
        <ComposerAttachments items={attachments}`)
update('desktop/ChatPane.tsx',"item.state === 'ready' && item.attachment ? [item.attachment]", "item.state === 'ready' && item.attachment && !/^(data:|de-upload:)/.test(item.attachment.url) ? [item.attachment]")
update('desktop/ChatPane.tsx',"console.warn('[upload] selection rejected', selection.error)","window.alert(selection.error)")
update('desktop/ChatPane.tsx','    if ((!v && ready.length === 0) || uploading || hasErrors) return',`    if (!v && ready.length) {window.alert('请说明如何处理附件');return}
    if (!v || uploading || hasErrors) return`)
update('api/client.ts','attachments: attachments?.length ? attachments : undefined,',`file: attachments?.length ? (()=>{
          const file=attachments[0],prefix=file.mime==='application/octet-stream'?'data:application/octet-stream;base64,':'data:text/plain;base64,'
          if(attachments.length===1&&/^de-upload:[a-f0-9]{32}$/.test(file.url))return {uploadId:file.url.slice('de-upload:'.length),name:file.name}
          if(attachments.length!==1||!file.url.startsWith(prefix))throw new ApiError('附件无效，请重新选择',400)
          return {name:file.name,dataBase64:file.url.slice(prefix.length)}
        })() : undefined,`)
// IM08: hydrate text drafts only after the organization and member have been verified.
transform('stores/composerDraftsStorage.ts','42cb2cb20bd3d34611cb0394',keep=>keep(1)
 .replace('export function loadComposerDrafts()',`let scopedKey=''
export function bindDraftStorage(org:string,user:string){
  flushComposerDrafts()
  scopedKey=STORAGE_KEY+'.de.'+JSON.stringify([org,user])
  return loadComposerDrafts()
}
export function loadComposerDrafts()`)
 .replaceAll("if (typeof localStorage === 'undefined')", "if (!scopedKey || typeof localStorage === 'undefined')")
 .replaceAll('Item(STORAGE_KEY','Item(scopedKey')
 .replace('pending = drafts',`pending = Object.fromEntries(Object.entries(drafts).filter(([,d])=>!!d.text).map(([id,d])=>[id,{text:d.text,attachments:[]}]))`))
update('components/AuthGate.tsx',"import {useApp} from '@/stores/app'",`import {useApp} from '@/stores/app'
import {bindDraftStorage,flushComposerDrafts} from '@/stores/composerDraftsStorage'`)
update('components/AuthGate.tsx','  useApp.getState().clearComposerDrafts()', '  flushComposerDrafts()')
update('components/AuthGate.tsx','      useAuth.setState(s=>','      useApp.setState({composerDrafts:bindDraftStorage(me.activeCompanyId,me.user.id)})\n      useAuth.setState(s=>')
transform('main.tsx','659b9a2e125d0af3109c742c',keep=>[keep(1,3),keep(7,12),`createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>)`].join('\n'))
transform('components/NotificationToasts.tsx','0f2e32c476a9bd2f8736ea84',keep=>keep(1)
  .replace("      setView('conversations')\n      select(conversationId)",`      if(!useConversations.getState().list.some(c=>c.id===conversationId))return
      window.dispatchEvent(new Event('de:show-chat'))
      setView('conversations')
      select(conversationId)`)
  .replaceAll("m.body || '(empty)'", "'收到一条新消息'"))
update('App.tsx','function Workspace(){',`import {isNotificationWindow} from '@/lib/runtime'
import {NotificationToasts} from '@/components/NotificationToasts'
import {NotificationWindow} from '@/components/NotificationWindow'
import {isMuted} from '@/stores/conversations'
function Workspace(){
  const unreadBadge=useConversations(s=>s.list.some(c=>!!c.unread&&!isMuted(c)))
  useEffect(()=>{window.cumora?.dock?.setUnreadDot(unreadBadge);return ()=>window.cumora?.dock?.setUnreadDot(false)},[unreadBadge])`)
update('App.tsx','return mobile?<MobileApp/>:<DesktopApp/>','return <>{mobile?<MobileApp/>:<DesktopApp/>}<NotificationToasts/></>')
update('App.tsx','export function App(){','export function App(){\n  if(isNotificationWindow)return <NotificationWindow/>')
update('desktop/Rail.tsx','import {useState,type ReactNode}', 'import {useEffect,useState,type ReactNode}')
update('desktop/Rail.tsx','  const [creating,setCreating]',`  useEffect(()=>{
    const open=()=>setTab('消息')
    window.addEventListener('de:show-chat',open)
    return ()=>window.removeEventListener('de:show-chat',open)
  },[])
  const [creating,setCreating]`)
transform('lib/i18n.ts','78f35739d10686fac6675c40',keep=>keep(1).replace('  return detectLocale()',"  return 'zh-CN'"))
// Share the full composer and file controls on narrow screens, not a second send path.
changes.set(path.join(root,'src/mobile/MobileApp.tsx'),`import {Rail} from '@/desktop/Rail'
import {ChatPane} from '@/desktop/ChatPane'
import {ConversationsPane} from '@/desktop/ConversationsPane'
import {useApp} from '@/stores/app'
export function MobileApp(){
 const selected=useApp(s=>s.selectedConversationId)
 return <Rail mobile><div className="grid h-full min-w-0 grid-cols-1">{selected?<ChatPane/>:<ConversationsPane onResizeStart={()=>{}}/>}</div></Rail>
}`)
update('desktop/ChatPane.tsx','{c?.title}{c && !deReadonly',`<button aria-label="返回会话列表" className="mr-2 md:hidden" onClick={()=>useApp.getState().selectConversation(null)}>‹</button>{c?.title}{c?.kind==='direct'&&c.members.some(id=>byId[id]?.kind==='agent')&&<span className="ml-2 text-xs rounded bg-emerald-50 px-2 py-1 text-emerald-700">数字员工</span>}{c && !deReadonly`)
update('desktop/ConversationsPane.tsx','>{c.title}</span>',`>{c.title}</span>{c.kind==='direct'&&c.members.some(id=>byId[id]?.kind==='agent')&&<span className="text-[11px] text-emerald-700 bg-emerald-50 rounded px-1 shrink-0">数字员工</span>}`)
update('desktop/Rail.tsx',"const tabs=",`import {IChat,IAgents,IDoc,ISettings,IPlus,ISearch} from '@/components/icons'
const icons=[IChat,IAgents,IDoc,ISettings]
const tabs=`)
update('desktop/Rail.tsx',"  return <div className=\"h-[100dvh] flex flex-col bg-paper text-ink-900\">",`  const count=list.reduce((n,c)=>n+(c.unread||0),0)
  function find(){ select('消息');if(mobile)useApp.getState().selectConversation(null);requestAnimationFrame(()=>document.querySelector<HTMLInputElement>('aside input')?.focus()) }
  return <div className="de-shell h-[100dvh] flex flex-col bg-paper text-ink-900" style={{paddingLeft:mobile?56:72}}>`)
update('desktop/Rail.tsx',"{companies[0]?.name}</header>",`<div className="flex w-full min-w-0 items-center gap-3 pl-4 pr-4" style={{paddingRight:window.deIM?152:16}}>
<strong className="truncate max-w-[40%]">{companies[0]?.name}</strong>
<button aria-label="定位消息搜索" style={{WebkitAppRegion:'no-drag'} as React.CSSProperties} onClick={find} className="min-w-0 flex items-center gap-2 rounded-lg px-3 py-1.5 text-ink-500 bg-cloud"><ISearch className="w-4 h-4"/><span className="truncate">搜索会话与消息</span>{!mobile&&<kbd className="text-xs">Ctrl K</kbd>}</button>
</div></header>`)
const railPath=path.join(root,'src/desktop/Rail.tsx'),rail=changes.get(railPath)
update('desktop/Rail.tsx',rail.slice(rail.indexOf('<nav aria-label='),rail.indexOf('</nav>')+6),`<nav aria-label="主导航" className="fixed left-0 top-0 bottom-0 flex flex-col items-center gap-2 bg-cloud border-r border-ink-100 py-3" style={{width:mobile?56:72}}>
  <div className="grid place-items-center rounded-xl bg-blue-600 text-white font-bold text-xl h-9 w-9 mb-3">微</div>
  {tabs.map((t,i)=>{const Icon=icons[i];return <button key={t} aria-label={t} aria-current={t===tab?'page':undefined} onClick={()=>select(t)} className={'relative grid justify-items-center gap-1 py-2 rounded-xl text-xs '+(t===tab?'bg-blue-100 text-blue-700':'text-ink-500 hover:bg-paper')} style={{width:mobile?48:60}}><Icon className="h-5 w-5"/>{t}{i===0&&count>0&&<span className="absolute top-0 right-0 rounded-full bg-red-600 px-1 text-white">{count>99?'99+':count}</span>}</button>})}
  {enabled&&<button aria-label="发起群聊" title="发起群聊" onClick={()=>setCreating(true)} className="py-2 text-xs text-skype-deep"><IPlus className="mx-auto h-5 w-5"/>发起群聊</button>}
</nav>`)
// Native emoji glyphs: don't fetch a third-party asset for each reaction.
transform('components/TwEmoji.tsx','8710c9cfe7d39ed270d5fd4b',`export function TwEmoji({emoji,size=16,className}:{emoji:string;size?:number;className?:string}) {
  return <span role="img" aria-label={emoji} className={className} style={{fontSize:size,lineHeight:1,display:'inline-block',verticalAlign:'text-bottom'}}>{emoji}</span>
}`)
// Receipt metadata is never inserted into the message body or the model transcript.
transform('stores/messages.ts','b4745081b5faa615996a4178',keep=>keep(1).replace('    id: m.id,\n    conversationId: m.conversationId,',`    id: m.id,
    ...{workState:(m as {workState?:string}).workState},
    conversationId: m.conversationId,`))
update('api/client.ts','export type WsEvent =',`export type WsEvent =
  | {type:'de.work';conversationId:string;origin:string;state:'running'|'completed'|'failed'}`)
update('App.tsx',"    if(event.type==='de.removed'){",`    if(event.type==='de.work'){
      deWorkEvent(event);return
    }
    if(event.type==='de.removed'){
      clearWork(event.conversationId)`)
update('App.tsx','function Workspace(){',`import {deWorkEvent,clearWork} from '@/deWork'
function Workspace(){`)
update('desktop/ChatPane.tsx','              const delay = wasInitial ? Math.min(i * 30, 200) : 0',`              const delay = wasInitial ? Math.min(i * 30, 200) : chatDelay(list,i,author?.kind==='agent')`)
update('desktop/ChatPane.tsx','export function ChatPane() {',`import {WorkBadge,chatDelay} from '@/deWork'
export function ChatPane() {`)
update('desktop/ChatPane.tsx','<MessageRow msg={m} author={author} delay={delay} animate={firstAnimation} />',`<MessageRow msg={m} author={author} delay={delay} animate={firstAnimation} />
                  <WorkBadge message={m}/>`)
changes.set(path.join(root,'src/deWork.tsx'),`import {create} from 'zustand'
import {useEffect,useState} from 'react'
import type {Message} from '@/types'
const labels={running:'正在处理',completed:'已回复',failed:'处理失败',unknown:'状态待确认'}
type State=keyof typeof labels
type Work={conversationId:string;origin:string;state:State;received:number}
const useWork=create<Record<string,Work>>(()=>({}))
export function deWorkEvent(event:Omit<Work,'received'>){
  const key=event.origin, all=useWork.getState()
  if(all[key]&&all[key].state!=='running')return
  const next={...all,[key]:{...event,received:Date.now()}}
  if(Object.keys(next).length>512)delete next[Object.keys(next)[0]]
  useWork.setState(next,true)
}
export function clearWork(room:string){
  useWork.setState(Object.fromEntries(Object.entries(useWork.getState()).filter(([,v])=>v.conversationId!==room)),true)
}
export function chatDelay(list:readonly Message[],i:number,agent:boolean){
  const current=list[i];if(!agent||!current?.quotedMessageId)return 0
  let ms=0
  for(let j=i-1;j>=0&&j>=i-2;j--){
    const prev=list[j];if(!prev||prev.authorId!==current.authorId||prev.quotedMessageId!==current.quotedMessageId)break
    ms+=Math.min(1150,360+Array.from(prev.body||'').length*22)
  }
  return ms
}
export function WorkBadge({message}:{message:Message&{workState?:State}}){
  const live=useWork(s=>s[message.id])
  const [expired,setExpired]=useState(false)
  const [elapsed,setElapsed]=useState(0)
  const entry=live?.conversationId===message.conversationId?live:null
  const saved=message.workState
  const state=saved&&saved!=='running'&&entry?.state==='running'?saved:entry?.state??saved
  useEffect(()=>{
    if(state!=='running')return
    const start=entry?.received??Date.now()
    const tick=setInterval(()=>setElapsed(Date.now()-start),500)
    const timer=setTimeout(()=>setExpired(true),Math.max(0,600000-(Date.now()-(entry?.received??Date.now()))))
    return ()=>{clearInterval(tick);clearTimeout(timer)}
  },[state,entry])
  if(!state||!Object.hasOwn(labels,state))return null
  const value=expired&&state==='running'?'unknown':state
  return <small role="status" data-work={value} className={'block text-right text-xs '+(value==='failed'?'text-red-600':value==='completed'?'text-emerald-700':'text-ink-500')}>{value==='running'?(elapsed<3000?'收到，我看一下。':elapsed<20000?'正在处理，稍等一下。':'还在处理中，已用 '+Math.floor(elapsed/1000)+' 秒'):labels[value]}</small>
}
`)
import {knowledge} from './knowledge.mjs'
await knowledge(root)
update('desktop/Rail.tsx',"const tabs=",`import {Knowledge} from './Knowledge'
const tabs=`)
update('desktop/Rail.tsx',"tab==='消息'?children:","tab==='消息'?children:tab==='知识库'?<Knowledge/>:")
update('desktop/Rail.tsx',"tab==='知识库'?<p>暂无已授权的知识库</p>:","")
for (const [file,text] of changes) fs.writeFileSync(file,text)
console.log('DE renderer:',changes.size,'sources transformed')
