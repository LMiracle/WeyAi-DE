"""Check four read-only PostgreSQL observations against the authenticated owner's DM history.
Observations in order: first DM complete, new worker ready, subsequent DB heartbeat, second DM complete.
"""
import hashlib
import math


def need(value, code):
    if not value: raise ValueError(code)


def clock(v):
    return type(v) in (int, float) and math.isfinite(v) and v > 0


def compare_phases(stages, history, device, assignment):
    need(len(stages)==4 and len(history)==4,'MISSING_PHASES')
    times=[]; seen=[]; expected=[]
    for x in stages:
        need(x['im_runs']==0 and x['im_llm']==0,'SECOND_ENGINE')
        need(len(x['seats'])==1,'ASSIGNMENT'); seat=x['seats'][0]
        need([seat.get(k) for k in ('tenant','employee','computer','assignment')]==['A','A-sales',device,assignment] and seat.get('active') is True,'ASSIGNMENT')
        need(clock(x['observed']),'DB_CLOCK');times.append(x['observed']);seen.append(seat['last_seen'])
    need(all(a<=b for a,b in zip(times,times[1:])),'DB_CLOCK')
    need(clock(seen[0]) and clock(seen[1]) and clock(seen[2]) and clock(seen[3]) and seen[0]<=seen[1]<=times[1]<seen[2]<=times[2] and seen[2]<=seen[3]<=times[3] and all(x['seats'][0]['version']=='weyai-de-resident/1' for x in stages),'FRESH_HEARTBEAT')
    room=history[0]['room'];ids=[r['id'] for r in history];need(len(set(ids))==4,'DIALOG_IDS')
    for i,r in enumerate(history):
        need(r['room']==room and r['author']==('A-sales' if i%2 else 'A-backup') and r['quote']==(ids[i-1] if i%2 else None),'OWNER_HISTORY')
        expected.append({**{k:r[k] for k in ('id','room','author','quote')},'body_sha':hashlib.sha256(r['body'].encode('utf8')).hexdigest()})
    first,restored,fresh,final=(x['rows'] for x in stages)
    need(len(first)>=2 and first==restored==fresh==final[:-2],'RESTART_HISTORY' if first!=restored or restored!=fresh else 'DIALOG_ROWS')
    need(len({r['id'] for r in final})==len(final) and all(r['room']==room and type(r['sequence']) is int for r in final) and all(a['sequence']<b['sequence'] for a,b in zip(final,final[1:])),'DIALOG_SEQUENCE')
    need([{k:r.get(k) for k in expected[0]} for r in final[-4:]]==expected,'DIALOG_ROWS')
    need(sum(r['quote'] in (ids[0],ids[2]) for r in final)==2,'DUPLICATE_QUOTE')
    # Authentication may also update last_seen. This proves fresh device activity, not a specific HTTP verb.
    return dict(confirmed_message_ids=ids,fresh_after_restart_last_seen=seen[2],observed_after_restart=times[1],observed_final_rows=len(final),computer=device,assignment=assignment)
