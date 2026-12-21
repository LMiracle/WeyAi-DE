import test_nodes20 as t,subprocess,json
x=t.NodeFixture();x.setUp()
try:
 x.stop();import os;os.environ.update(DE_NODE_IMAGE='sha256:'+'a'*64,DE_NODE_TASK_KEY_FILE=str(x.folder/'task.key'),DE_SERVER_TLS_CERT=str(x.cert));(x.folder/'task.key').write_bytes(os.urandom(32));x.boot();x.api('node/register',x.reg);x.msg['report']=dict(json.loads(json.dumps(x.msg['report'])),hostName='node-host-qa',ready=True);x.api('node/report',x.msg)
 packet=dict(token='fixture-root',url='https://127.0.0.1:'+str(x.s.server_port),ca=x.cert.read_text());subprocess.run(['node','../../qa/validation/node20/servers44.cjs'],input=json.dumps(packet).encode(),check=True,timeout=60)
finally:x.doCleanups()
