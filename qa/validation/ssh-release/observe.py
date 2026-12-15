"""QA-only observer ahead of the unmodified forced entry. Do not record input, keys, raw commands or env."""
import os, sys
parts=os.environ.get('SSH_ORIGINAL_COMMAND','').split(' ')
verb=parts[1] if len(parts)==3 and parts[0]=='de-release' and parts[1] in ('probe','apply','inspect','presence','upload-runtime','upload-employee') else 'rejected'
with open('/tmp/qa-verbs','a') as out:print(os.geteuid(),verb,file=out)
os.execve('/usr/bin/python3',['/usr/bin/python3','-I','-B','/opt/weyai-de/trusted/ssh_gateway.py'],{'PATH':'/usr/bin:/bin','LANG':'C','SSH_ORIGINAL_COMMAND':os.environ.get('SSH_ORIGINAL_COMMAND','')})
