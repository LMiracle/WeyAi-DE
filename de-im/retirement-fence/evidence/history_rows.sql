-- Fixed, read-only host query. Bind $1 workspace, $2 original direct room,
-- $3 responsible member, $4 employee. No session token, body or secret is returned.
-- NULL/no row is not empty history. Check the trusted DB realm separately.
WITH room AS MATERIALIZED (
    SELECT c.id FROM public.conversations AS c
    WHERE c.company_id = $1 AND c.id = $2 AND c.kind = 'direct' AND $3 <> $4
      AND (SELECT array_agg(cm.participant_id::text ORDER BY cm.participant_id::text COLLATE "C")
           FROM public.conversation_members AS cm
           WHERE cm.company_id = c.company_id AND cm.conversation_id = c.id)
          = (SELECT array_agg(v ORDER BY v COLLATE "C") FROM unnest(ARRAY[$3,$4]::text[]) AS who(v))
), history AS MATERIALIZED (
    SELECT m.id, m.sequence, m.author_id, m.kind, m.body, m.quoted_message_id, m.conversation_id
    FROM public.messages m JOIN room r ON r.id = m.conversation_id
    ORDER BY m.sequence LIMIT 2000
)
SELECT CASE WHEN count(m.id) >= 2000 THEN NULL ELSE coalesce(jsonb_agg(jsonb_build_array(
    m.id,m.sequence,m.author_id,m.kind,encode(sha256(convert_to(m.body,'UTF8')),'hex'),
    CASE WHEN m.quoted_message_id IS NOT NULL THEN jsonb_build_array(
        m.quoted_message_id,q.sequence,q.author_id,q.kind,
        encode(sha256(convert_to(left(q.body,240),'UTF8')),'hex')) END
) ORDER BY m.sequence) FILTER (WHERE m.id IS NOT NULL),'[]'::jsonb) END AS rows
FROM room r LEFT JOIN history m ON m.conversation_id=r.id
LEFT JOIN public.messages q ON q.id=m.quoted_message_id AND q.conversation_id=r.id
GROUP BY r.id;
