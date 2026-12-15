BEGIN READ ONLY;
WITH dm AS (SELECT id FROM conversations WHERE id=:'dm' AND company_id='A' AND kind='direct'),
rows AS (SELECT m.* FROM messages m JOIN dm ON m.conversation_id=dm.id WHERE company_id='A'),
expected AS (SELECT 1 FROM rows WHERE id=:'message' AND kind='text' AND author_id='A-requester' AND body='Reply with only DE-'||:'nonce'||'.' AND client_id='t03-'||:'nonce'),
answer AS (SELECT 1 FROM rows WHERE id=:'reply' AND kind='text' AND author_id='A-sales' AND body='DE-'||:'nonce' AND quoted_message_id=:'message')
SELECT json_build_object('request',(SELECT count(*) FROM expected),'reply',(SELECT count(*) FROM answer),'rows',(SELECT count(*) FROM rows),'members',(SELECT json_agg(participant_id ORDER BY participant_id) FROM conversation_members WHERE company_id='A' AND conversation_id=:'dm'),'sales_posts',(SELECT count(*) FROM messages WHERE author_id='A-sales'),'llm_calls',(SELECT count(*) FROM llm_calls),'agent_runs',(SELECT count(*) FROM agent_runs),'assigned',(SELECT count(*) FROM participants p JOIN computers c ON (c.id,c.company_id)=(p.computer_id,p.company_id) WHERE p.company_id='A' AND p.id='A-sales' AND p.kind='agent' AND p.departed_at IS NULL AND c.name='t03-sales-only' AND c.revoked_at IS NULL));
COMMIT;
