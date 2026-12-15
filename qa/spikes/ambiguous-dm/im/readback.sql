BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
WITH streams AS (
  SELECT c.id, (SELECT jsonb_agg(cm.participant_id ORDER BY cm.participant_id) FROM conversation_members cm
    WHERE (cm.company_id,cm.conversation_id)=(c.company_id,c.id)) members,
    (SELECT coalesce(jsonb_agg(jsonb_build_object('id',m.id,'author',m.author_id,'text',m.body,'quote',m.quoted_message_id)
      ORDER BY m.sequence),'[]'::jsonb) FROM messages m WHERE (m.company_id,m.conversation_id)=(c.company_id,c.id)) AS rows
  FROM conversations c WHERE (c.company_id,c.kind)=('A','direct') AND c.id IN (:'r',:'p',:'m')
), sales AS (SELECT * FROM jsonb_to_recordset(:'sales'::jsonb) x("order" text,sold_at timestamptz,region text,cny int)),
refunds AS (SELECT * FROM jsonb_to_recordset(:'refunds'::jsonb) x("order" text,refunded_at timestamptz,cny int)),
week_range AS (SELECT '2026-11-30T00:00:00+08'::timestamptz AS lo, '2026-12-07T00:00:00+08'::timestamptz AS hi),
ledger AS (
  SELECT region,cny AS sale,0 AS refund FROM sales,week_range w WHERE sold_at>=w.lo AND sold_at<w.hi
  UNION ALL SELECT s.region,0,r.cny FROM refunds r JOIN sales s USING("order"),week_range w WHERE refunded_at>=w.lo AND refunded_at<w.hi
), totals AS (SELECT region,sum(sale) AS sales,sum(refund) AS refunds,sum(sale-refund) AS net FROM ledger GROUP BY GROUPING SETS ((region),()))
SELECT jsonb_build_object(
 'at',clock_timestamp(),'backendPid',pg_backend_pid(),'transactionSnapshot',txid_current_snapshot()::text,
 'originEmployeeReplies',jsonb_build_object('A-requester',(SELECT count(*) FROM messages WHERE company_id='A' AND conversation_id=:'r' AND author_id='A-sales'),'A-peer',(SELECT count(*) FROM messages WHERE company_id='A' AND conversation_id=:'p' AND author_id='A-sales')),
 'roles',(SELECT jsonb_object_agg(user_id,role) FROM company_members WHERE company_id='A' AND user_id IN ('A-requester','A-peer','A-manager')),
 'histories',(SELECT jsonb_object_agg(id,jsonb_build_object('members',members,'rows',rows)) FROM streams),
 'persistedOrder',(SELECT jsonb_agg(id ORDER BY created_at,id) FROM messages WHERE company_id='A' AND conversation_id IN (:'r',:'p',:'m')),
 'bOwnMembers',(SELECT jsonb_agg(cm.participant_id ORDER BY cm.participant_id) FROM conversation_members cm JOIN conversations c ON c.company_id=cm.company_id AND c.id=cm.conversation_id WHERE c.company_id='B' AND c.id=:'b' AND c.kind='direct'),
 'bOwnPosts',(SELECT count(*) FROM messages WHERE company_id='B' AND conversation_id=:'b'),
 'employeePosts',(SELECT count(*) FROM messages WHERE author_id='A-sales'),
 'assigned',(SELECT count(*) FROM participants p JOIN computers c ON (c.id,c.company_id)=(p.computer_id,p.company_id) WHERE p.company_id='A' AND p.id='A-sales' AND p.kind='agent' AND p.departed_at IS NULL AND c.name='a04-device' AND c.revoked_at IS NULL),
 'llmCalls',(SELECT count(*) FROM llm_calls),'agentRuns',(SELECT count(*) FROM agent_runs),
 'amounts',(SELECT jsonb_object_agg(coalesce(region,'total'),to_jsonb(t)-'region') FROM totals t));
COMMIT;
