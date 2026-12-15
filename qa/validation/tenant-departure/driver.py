"""Replace only the operator's departure trigger; all observers are shared."""
from contextlib import closing
from http.client import HTTPConnection
from http.cookies import SimpleCookie
import json
import re

from fixture import ADMIN, HERE, ORG, activation, emit, load, need, rt


def trigger(root, seat, mode):
    # Fresh make_server/grant, no previous session or departure POST.
    with activation.console_server(seat.delivery) as (port, grant):
        if mode == 'ui':
            driver = load('_departure_ui', HERE.parent/'tenant-departure-ui/driver.py')
            receipt = driver.drive(root, port, grant, ORG, seat.employee, seat.digest, mode='native')
            need(receipt.get('state') == 'departed' and receipt.get('retire_posts') == 1 and
                 receipt.get('cancel_posts') == 0 and receipt.get('checks') == 6, 'BROWSER_RECEIPT')
            emit('observation', {'browser': {k:receipt[k] for k in ('state','retire_posts','cancel_posts','checks')}})
            return
        with closing(HTTPConnection('127.0.0.1', port, timeout=58)) as conn:
            origin, cookie = f'http://127.0.0.1:{port}', None

            def request(method, path, body=None):
                headers = {'Origin': origin}
                if cookie:
                    headers['Cookie'] = cookie
                if body is not None:
                    headers['Content-Type'] = 'application/json'
                conn.request(method, path, None if body is None else rt.encode(body), headers)
                with conn.getresponse() as response:
                    raw = response.read(65537)
                    need(len(raw) <= 65536, 'CONTROL_RESPONSE_LIMIT')
                    return response.status, response.getheader('Set-Cookie'), json.loads(raw)

            status, header, value = request('POST', '/api/session', {'grant': grant})
            jar = SimpleCookie(header or '')
            need(status == 200 and value == {'ok': True} and len(jar) == 1, 'CONTROL_SESSION')
            name, item = next(iter(jar.items()))
            need(re.fullmatch(r'weyde_tenant_[a-f0-9]{16}', name) and item['httponly'], 'CONTROL_COOKIE')
            cookie = f'{name}={item.value}'
            status, _, value = request('GET', '/api/tenants')
            need(status == 200 and value.get('actor') == ADMIN, 'CONTROL_ACTOR')
            path = f'/api/tenants/{ORG}/employees/{seat.employee}'
            status, _, detail = request('GET', path)
            need(status == 200, 'CONTROL_DETAIL')
            preview = detail['departure']
            flattened = seat.binding['target'] | {k:v for k,v in seat.binding.items() if k != 'target'}
            need(preview['state'] == 'eligible' and preview['deployment'] == flattened and
                 preview['checks'] == dict.fromkeys(seat.checks, False), 'CONTROL_ELIGIBLE_BINDING')
            emit('observation', {'control_preview': preview})
            status, _, result = request('POST', path+'/retire', {'confirm': True, 'deployment': flattened})
            emit('observation', {'control_retire': dict(http=status, state=result.get('state'),
                       checks=result.get('checks'), error=result.get('error'))})
            need(status in (200, 202) and result['deployment'] == flattened, 'CONTROL_RETIRE_RESPONSE')
            fetched, _, detail = request('GET', path)
            need(fetched == 200 and detail['departure'] == result and detail['activation'] == 'departure_fenced',
                 'CONTROL_FENCE_READBACK')
