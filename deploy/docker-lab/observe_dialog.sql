-- Diagnostic query for the isolated synthetic Docker lab. No writes, credentials, or unscoped bodies.
-- psql: -X -A -t -q -w -v ON_ERROR_STOP=1 -v device=<assigned computer> -v room=<owner DM id>
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout = '4s';
SET LOCAL TIME ZONE 'UTC';
WITH seat AS (
  SELECT c.id AS computer, p.id AS employee, p.company_id AS tenant,
         p.runtime_assignment_id AS assignment, c.revoked_at IS NULL AS active,
         c.daemon_version AS version, extract(epoch FROM c.last_seen_at) AS last_seen
  FROM participants p JOIN computers c ON (c.company_id,c.id)=(p.company_id,p.computer_id)
  WHERE p.company_id='A' AND p.id='A-sales' AND p.kind='agent' AND p.departed_at IS NULL AND c.id=:'device'
), history AS (
  SELECT id, conversation_id AS room, author_id AS author, quoted_message_id AS quote,
         encode(sha256(convert_to(body,'UTF8')),'hex') AS body_sha, sequence
  FROM messages WHERE company_id='A' AND conversation_id=:'room' AND kind='text'
)
SELECT json_build_object(
  'observed', extract(epoch FROM clock_timestamp()),
  'seats', coalesce((SELECT json_agg(seat) FROM seat), '[]'::json),
  'rows', coalesce((SELECT json_agg(history ORDER BY sequence) FROM history),'[]'::json),
  'im_runs', (SELECT count(*) FROM agent_runs),
  'im_llm', (SELECT count(*) FROM llm_calls));
COMMIT;
