"""Bind one already authenticated native member to a group and, for its owner, one greeting DM."""
import re
from types import SimpleNamespace

# Subset of the installed sales worker's direct greeting vocabulary. No tool prompts.
GREETING = re.compile(r'(?:你好|您好|哈喽|嗨|早上好|上午好|下午好|晚上好|hello|hi|hey)[！!。.、，,\s]*', re.I)


def bind(native, im, actor):
    if actor not in ('A-backup', 'A-peer') or not im.group or not im.dm or im.group == im.dm:
        raise ValueError('TEAM_ROOMS')
    direct = im.dm if actor == 'A-backup' else None
    prefix = '/api/conversations/'
    private = prefix + direct if direct else None
    members = SimpleNamespace(port=im.port, rooms={actor:im.group}, _tokens=im._tokens, owner=im.owner)

    class TeamWeb(native):
        @property
        def visible_rooms(self):
            return {im.group, direct} if direct else {im.group}

        def destination(self, request):
            if request.get('method') == 'POST':
                for room in self.visible_rooms:
                    if request.get('target') == prefix + room + '/messages':
                        return room
            return None

        def consumers(self, room):
            if room == im.group:
                return ('A-sales', 'A-finance')
            if direct and room == direct:
                return ('A-sales',)
            return ()

        def _allowed(self, method, path, query, body):
            if path == prefix + 'direct':
                return False  # never create another DM from this entry
            if private and method == 'POST' and path in (private+'/messages', private+'/typing'):
                # Reuse the native validator including query, clientId, typing and schema checks.
                suffix = path[len(private):]
                if not super()._allowed(method, prefix + im.group + suffix, query, body):
                    return False
                if suffix == '/typing':
                    return True
                text = body['body']
                return ('quotedMessageId' not in body and len(text) <= 800 and
                        GREETING.fullmatch(text) is not None)
            return super()._allowed(method, path, query, body)

    return TeamWeb(members)
