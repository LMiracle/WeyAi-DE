"""Cumora per-device reader and single-use conditional group reply writer."""
from contextlib import closing
from http.client import HTTPConnection
import json
import re
from threading import Lock
from model_bridge import require


class GroupPeer:
    def __init__(self, turn, port, token):
        self.turn=turn
        self.port=port
        self._token=token
        self._lock=Lock()
        self._pending=None
        require(re.fullmatch('[A-Za-z0-9_.-]{1,80}', turn.binding['group']), 'GROUP_ID')

    def _api(self, path, body=None):
        headers={'Authorization':'Bearer '+self._token,'X-Company-Id':self.turn.binding['workspace'],
                 'Content-Type':'application/json'}
        with closing(HTTPConnection('127.0.0.1',self.port,timeout=12)) as conn:
            conn.request('GET' if body is None else 'POST','/runtime/'+path,body,headers)
            reply=conn.getresponse()
            require(reply.status==200,'GROUP_HTTP_'+str(reply.status))
            return json.loads(reply.read(131072))

    def read_draft(self, after):
        with self._lock:
            require(self._pending is None and type(after) is int and after>=0,'GROUP_CURSOR')
            page=self._api('de-group-events-v2/'+self.turn.binding['group']+'/'+str(after))
            if page.get('message'):require(page['next']==after+1,'GROUP_GAP')
            draft=self.turn.prepare(page)
            if draft:
                host=self.turn.host
                with host.lock:
                    host._check(host.generation)
                    self._pending=(json.dumps(draft).encode(),host.generation)
            return draft

    def commit(self, draft):
        with self._lock:
            pending=self._pending
            self._pending=None
            if pending is None or pending[0]!=json.dumps(draft).encode():raise ValueError('GROUP_DRAFT')
            host=self.turn.host
            with host.lock:
                host._check(pending[1])
                result=self._api('de-group-reply',pending[0])
            effects=result.get('sideEffects')
            if not result.get('ok'):
                require(effects==[] and result.get('text') in ('DE_GROUP_CHANGED','DE_GROUP_ROSTER_CHANGED'),'GROUP_UNKNOWN')
                return 'stale'
            require(result['exitCode']==0 and len(effects)==1,'GROUP_UNKNOWN')
            effect=effects[0];b=self.turn.binding
            require(effect.get('messageId') and effect['companyId']==b['workspace'] and
                    effect['authorId']==b['employee'] and effect['conversationId']==b['group'] and
                    effect['quotedMessageId']==draft['root'],'GROUP_UNKNOWN')
            return 'posted'
