"""Derive the one-turn browser driver from the frozen official-Web harness."""
from pathlib import Path

from unpaired_scene import PRIOR, need, splice


def prepare_browser(tmp):
    source = (PRIOR/'browser.mjs').read_text(encoding='utf8')
    source = splice(source, "const route=`/api/tenants/${f.org}/employees/${f.emp}`, room=`/api/conversations/${f.room}`;",
                    "const route=`/api/tenants/${f.org}/employees/${f.emp}`; let room=null;")
    source = splice(source, "const writes=['/api/session',route,route+'/freeze',route+'/onboard',route+'/replace-container'];",
                    "const writes=['/api/session',route,route+'/freeze',route+'/onboard'];")
    source = splice(source, "out.dialogs===1&&[f.profile.host,f.profile.name,f.profile.owner].every(x=>p.message.includes(x)) ||\n      replaceId&&out.dialogs===2&&[f.profile.host,f.profile.name,replaceId].every(x=>p.message.includes(x))",
                    "out.dialogs===1&&[f.profile.host,f.profile.name,f.profile.owner,'将为本员工配对专属设备、绑定负责人私聊。'].every(x=>p.message.includes(x))")
    source = splice(source, "const approved=u.pathname!==route+'/replace-container'||q.postData===JSON.stringify({digest:out.digest,container_id:replaceId});",
                    "const approved=u.pathname!==route+'/onboard'||confirmOnboard&&out.dialogs===1&&q.postData===JSON.stringify({digest:out.digest});")
    source = splice(source, "details.at(-1)?.activation==='prepared'", "details.at(-1)?.activation==='pair_available'")
    source = splice(source, "out.stage='onboard';confirmOnboard=true;await click(el('#onboard'));await wait(()=>out.onboard,52000);confirmOnboard=false;",
                    "out.stage='onboard';confirmOnboard=true;await click(el('#onboard'));await wait(()=>out.onboard,125000);confirmOnboard=false;")
    source = splice(source, "out.stage='native_entry';await next('native');",
                    "out.stage='native_entry';const native=await next('native');need(/^[-A-Za-z0-9_]{1,80}$/.test(native.room),'NATIVE_NEW_ROOM');f.room=native.room;room=`/api/conversations/${f.room}`;")
    source = splice(source, "permit=['/api/auth/ws-ticket','/api/conversations/direct',room+'/read',room+'/typing'].includes(u.pathname);",
                    "permit=['/api/auth/ws-ticket',room+'/read',room+'/typing'].includes(u.pathname);")
    source = splice(source, "out.stage='member_reply_'+turn;", "emit({event:'accepted',id,http:status});\n  out.stage='member_reply_'+turn;")
    first = "  await turn(1);\n"
    end = "out.stage='done';"
    need(source.count(first)==1 and source.count(end)==1,'ONE_TURN_TEMPLATE_DRIFT')
    before, after=source.split(first,1)
    _, tail=after.split(end,1)
    source=before+first+"  need(out.member_writes.length===1&&out.dialogs===1&&JSON.stringify(out.posts)===JSON.stringify(writes),'WRITE_COUNTS');"+end+tail
    file = tmp/'browser.mjs'
    file.write_bytes(source.encode('utf-8'))
    return file
