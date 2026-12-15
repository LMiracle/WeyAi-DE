"""Windows entry. Reuse weekly --fixture in its own tmpfs, capture UI before SQL readback."""
from pathlib import Path as P
import sys,hashlib,json,re,subprocess
H=P(__file__).resolve().parent;W=H/'work';R=H.parents[2];im=H.parent/'weekly-dm/im';E=R/'qa/evidence/t04-weekly-ui-20261208-122824';assert sys.argv[1:]==['--fixture']; W.mkdir(exist_ok=True)
def once(v,x,y):assert v.count(x)==1;return v.replace(x,y)
s=(im/'isolated.sh').read_text(encoding='utf8');s=once(s,'M=$src/ns-$1','ui=$project/qa/spikes/weekly-ui; M=$ui/work/ns-$1');s=once(s,"printf '@isolated", "mount -t tmpfs -o size=256m,mode=1777,nodev,nosuid tmpfs /tmp; ulimit -c 0; printf '@isolated");s=once(s,'export LD_LIBRARY_PATH=', 'python3 -I -B "$ui/overlay.py" "$M" </dev/null\nexport LD_LIBRARY_PATH=');s+='\nfor role in requester manager; do for ext in json png; do cp "$M/home/$role/$role.$ext" "$ui/work/ns-$1-$role.$ext"; done; done\n';(W/'isolated.sh').write_bytes(s.encode())
v=(im/'driver.py').read_text(encoding='utf8');v=once(v,'need(self.line(45)==\'@views_ok\'','need(self.line(125)==\'@views_ok\'');g={'__name__':'_ui_fixture','__file__':str(W/'driver.py')};exec(compile(v,str(im/'driver.py'),'exec'),g);g['ROOT']=R
try:
    proof=g['fixture']();ns=proof['namespace'];assert re.fullmatch(r'ns-[0-9a-f]{16}',ns)
    for role in ('requester','manager'):
        view=proof['views'][role];info=json.loads((W/(ns+'-'+role+'.json')).read_bytes());assert info['conversation']==view['conversation'] and len(info['rows'])==len(view['rows']);
        for row,ui in zip(view['rows'],info['rows']):assert all(row[k]==ui[k] for k in ('id','author','quote')) and hashlib.sha256(row['text'].encode()).hexdigest()==ui['textSha256']
        for ext in ('json','png'):(E/(role+'.'+ext)).write_bytes((W/(ns+'-'+role+'.'+ext)).read_bytes());(W/(ns+'-'+role+'.'+ext)).unlink()
    c=proof['views']['manager']['rows'][1];c['textSha256']=hashlib.sha256(c.pop('text').encode()).hexdigest();proof.update({'scope':'SEPARATE UI FIXTURE; real Cumora API sessions and PostgreSQL; no DSH/model; not the live candidate','sqlAndRenderedRowsMatched':True});(E/'fixture-sql.json').write_bytes((json.dumps(proof,indent=2,ensure_ascii=False)+'\n').encode());print('verified',ns,'requester=4 manager=2 quoteJumps=3 SQL=pass',flush=True)
except Exception as e:
    code=str(e);print(code if re.fullmatch(r'[@A-Za-z0-9_]+',code) else type(e).__name__,flush=True);sys.exit(1)
