-- Independent psql session; explicit projection excludes all credential data.
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT jsonb_build_object(
  'db_now', transaction_timestamp(),
  'devices', coalesce((SELECT json_agg(d ORDER BY d.id) FROM (
    SELECT id, name, kind, owner_user_id AS owner, status, paired_at, revoked_at,
           last_seen_at AS last_heartbeat, daemon_version
      FROM computers WHERE company_id='A' AND kind='local'
  ) d), '[]'::json),
  'assignments', coalesce((SELECT json_agg(a ORDER BY a.agent) FROM (
    SELECT id AS agent, computer_id AS computer, engine, runtime_assignment_id AS assignment_generation
      FROM participants WHERE company_id='A' AND kind='agent' AND departed_at IS NULL
  ) a), '[]'::json),
  'members', coalesce((SELECT json_agg(x ORDER BY x.id) FROM (
    SELECT p.id, p.kind, cm.role FROM participants p
    JOIN company_members cm ON (cm.company_id,cm.user_id)=(p.company_id,p.id)
    WHERE p.company_id='A'
  ) x), '[]'::json),
  'messages', coalesce((SELECT json_agg(m ORDER BY m.room,m.sequence) FROM (
    SELECT m.id, m.conversation_id AS room, m.author_id AS author, m.body,
           m.quoted_message_id AS quote, m.sequence, c.kind AS room_kind,
           (SELECT json_agg(cm.participant_id ORDER BY cm.participant_id)
              FROM conversation_members cm WHERE (cm.company_id,cm.conversation_id)=(c.company_id,c.id)) AS members
      FROM messages m JOIN conversations c ON (m.company_id,m.conversation_id)=(c.company_id,c.id)
     WHERE m.company_id='A' AND c.kind='direct'
       AND EXISTS (SELECT 1 FROM conversation_members cm WHERE (cm.company_id,cm.conversation_id)=(c.company_id,c.id)
                   AND cm.participant_id='A-sales')
  ) m), '[]'::json),
  'agent_runs', (SELECT count(*) FROM agent_runs),
  'llm_calls', (SELECT count(*) FROM llm_calls)
);
COMMIT;
