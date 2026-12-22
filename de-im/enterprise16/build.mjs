// Minimal exact-context applicator for this offline scratch image (no git/busybox).
import fs from 'node:fs'
const read=p=>fs.readFileSync(p,'utf8').replaceAll('\r\n','\n')
for(const patch of ['conditional-send','targeted-pair','group-membership-read','group-events-read','group-candidate-basis','dual-version-reply','group-write-scope','team-contribution','resident-siblings','direct-incoming','handoff','contiguous-retry','human-group','work-state','binary-upload','group-discovery','mention-clock','chat-bubbles','colleague']) {
  const diff=read(`/overlay/employee-${patch}.patch`)
  const sections=diff.split(/^\+\+\+ b\//m).slice(1)
  if(!sections.length) throw Error(patch)
  for(const section of sections){
    const [path,...chunks]=section.split(/^@@ .*?@@.*\n/m)
    const file=path.trim()
    if(!/^server\/src\/[\w/-]+\.ts$/.test(file)||!chunks.length) throw Error(file)
    let source=fs.existsSync(file)?read(file):''
    for(const chunk of chunks){
      const lines=chunk.split('\n');let old='',next=''
      for(const line of lines){
        if(!line||line.startsWith('diff --git')||line.startsWith('--- '))break
        if(!' +-'.includes(line[0])) throw Error(patch)
        if(line[0]!=='+')old+=line.slice(1)+'\n'
        if(line[0]!=='-')next+=line.slice(1)+'\n'
      }
      if(old ? source.split(old).length!==2 : source!=='') throw Error('context drift: '+patch+' '+file+' '+old.slice(0,60))
      source=source.replace(old,()=>next)
    }
    fs.writeFileSync(file,source,{mode:0o644})
  }
}
// Only the private gateway can mint chat attachment descriptors. Body parsers remain bounded.
const policy='shared/attachments.ts'
let source=read(policy)
for(const key of ['FILE','TOTAL']){
  const prefix='export const ATTACHMENT_MAX_'+key+'_BYTES = '
  const old=prefix+'25 * 1024 * 1024'
  if(source.split(old).length!==2)throw Error('attachment policy drift')
  source=source.replace(old,prefix+'Number.MAX_SAFE_INTEGER')
}
fs.writeFileSync(policy,source)
let script=read('/lab/run.sh')
for(const [key,value] of [['TMPDIR=/tmp','TMPDIR=/run/im TSX_DISABLE_CACHE=1'],['node --import tsx /app/lab-host.ts','DE_INTERNAL_TOKEN="${DE_INTERNAL_TOKEN:?}" DE_IM_SIGNING_KEY="${DE_IM_SIGNING_KEY:-}" DE_TRANSFER_KEY="${DE_TRANSFER_KEY:-}" DE_EMPLOYEE_TARGETED_PAIR=1 node --import tsx /app/main.mjs'],['NODE_ENV=test','NODE_ENV=production'],['-c unix_socket_permissions=0700','-c unix_socket_permissions=0700 -c log_min_error_statement=panic -c log_parameter_max_length_on_error=0']]){
  if(script.split(key).length!==2) throw Error('launcher drift')
  script=script.replace(key,()=>value)
}
fs.writeFileSync('/launch.sh',script)
fs.symlinkSync('/state/app/uploads','server/uploads')
