"""Install an observer-only QA transport in private tmpfs. No signed file changes."""
import hashlib, sys
from pathlib import Path
src=Path(sys.argv[1]);dst=Path(sys.argv[2]);source=src.read_bytes()
assert hashlib.sha256(source).hexdigest()=='0422387f7b7cf4df1fa8581cc6130cfd8cc6f5eee48845193e4047d33cd126d4'
s=source.decode('utf8')
def change(a,b):
    global s
    assert s.count(a)==1;s=s.replace(a,b)
change("peerReply='合计'+(Number(a)+Number(c))+'元。';", "await inputChecked;peerReply=await askHost(ints[0][0],reqHash,emit);")
change("let requests=0,reqHash,peerReply;", "let requests=0,reqHash,peerReply,release;const inputChecked=new Promise(r=>release=r);")
change("sha(body)]);stage='reply';", "sha(body)]);emit('observed-input',{room:dm,origin,author:input.author,body_sha256:input.body_sha256});release();stage='reply';")
change("peer:'scripted-loopback'", "peer:'metered-host-pipe'")
change("id:'synthetic-local'", "id:'metered-local-envelope'")
(dst/'human.mjs').write_text("import {askHost} from './model-pipe.mjs';\n"+s,encoding='utf8');(dst/'model-pipe.mjs').write_bytes(Path(__file__).with_name('model-pipe.mjs').read_bytes())
