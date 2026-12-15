"""Read-only witness audit: socket events must originate in the IM host, not the employee."""
import json
import sys
from pathlib import Path


def verify(event):
    client, db = event['client'], event['sql']
    sockets = event['imConnections']
    slots = ('old', 'next', 'last', 'peer')
    assert len(sockets) == 8
    assert set(x['slot'] for x in sockets) == set(slots)
    for slot in slots:
        assert [x['event'] for x in sockets if x['slot'] == slot] == ['open', 'close']
    edges = [(x['slot'], x['event']) for x in sockets]
    sequence = [('peer','open'), ('old','open'), ('old','close'), ('next','open'), ('next','close'), ('last','open'), ('last','close'), ('peer','close')]
    assert edges == sequence, edges
    answers = client['answers']
    assert [x['slot'] for x in answers] == ['old','peer','peer','next','next','last','peer']
    assert [x['pid'] for x in answers] == [client['proc'][x['slot']] for x in answers]
    assert len(set(client['proc'].values())) == len(set(client['devices'].values())) == 4
    assert client['rows'] == db['rows'] and len(db['rows']) == 14
    rows = {r['id']: r for r in db['rows']}
    assert len(rows) == 14
    for i, a in enumerate(answers, 1):
        reply, question = rows[a['id']], rows[a['quote']]
        assert reply['quote'] == question['id'] and reply['author'] == a['employee']
        assert reply['room'] == question['room'] == client['rooms'][a['employee']]
        assert question['author'] == 'A-requester' and question['body'] == f'接续检查 {i}'
    assert client['exitObserved'] == {s:{'rc':0,'signal':None} for s in ('old','next')}
    assert [client['stops'][s]['reason'] for s in ('old','next')] == ['REVOKED','EXPIRED']
    controls = {(a['slot'], a['step']): a['value'] for a in event['controls']}
    leases = [controls[s,'activate'] for s in ('old','next','last')]
    assert [b['generation'] for b in leases] == [1,2,3]
    assert all(a['expires_ms'] <= b['starts_ms'] for a,b in zip(leases, leases[1:]))
    assert controls['next','withhold']['noticeDelivered'] is False
    assert controls['next','early']['error'] == controls['last','early']['error'] == 'LEASE_OUTSTANDING'
    assert leases[1]['starts_ms'] <= answers[4]['at'] < leases[1]['expires_ms'] <= client['stops']['next']['at']
    assert controls['old','restore']['error'] == 'REVOKED' and controls['next','restore']['error'] == 'EXPIRED'
    assert db['bindings'] == {'A-sales':client['devices']['last'],'A-finance':client['devices']['peer']}
    assert [db['devices'][client['devices'][s]] for s in slots] == [True, True, False, False]
    assert db['cloudModels'] == db['cloudRuns'] == 0
    return {'im_socket_events':len(sockets),'human_questions':len(answers),'stored_rows':len(rows),'employee_generations':len(leases),'clean_worker_exits_observed':len(client['exitObserved'])}


if __name__ == '__main__':
    record = json.loads(Path(sys.argv[1]).read_text(encoding='utf8'))
    assert record['result'] == 'PASS' and record['exit'] == 0 and len(record['events']) == 1
    print(json.dumps(verify(record['events'][0])))
