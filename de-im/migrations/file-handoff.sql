CREATE OR REPLACE FUNCTION de_team_capture() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE d jsonb; r jsonb;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM conversations WHERE company_id=NEW.company_id AND id=NEW.conversation_id AND kind='group')
       OR NOT EXISTS (SELECT 1 FROM participants WHERE company_id=NEW.company_id AND id=NEW.author_id AND kind='agent') THEN RETURN NEW; END IF;
    IF TG_OP<>'INSERT' OR NEW.kind IS DISTINCT FROM 'text' OR ((NEW.attachment IS NOT NULL OR COALESCE(NEW.attachments,'[]'::jsonb)<>'[]'::jsonb) AND NOT COALESCE((
         NEW.attachments::jsonb=jsonb_build_array(NEW.attachment::jsonb)
         AND NEW.attachment->>'name'='handoff.txt' AND NEW.attachment->>'mime'='text/plain'
         AND NEW.attachment->>'key' ~ '^attachments/[a-f0-9]{32}[.]txt$'
         AND NEW.attachment->>'url'='/uploads/'||(NEW.attachment->>'key')
         AND (NEW.attachment->>'size')::integer BETWEEN 1 AND 4096
         AND NEW.body='已提交 handoff.txt' AND current_setting('weyde.handoff_key',true)=NEW.attachment->>'key'
         AND EXISTS(SELECT 1 FROM messages h WHERE h.company_id=NEW.company_id AND h.conversation_id=NEW.conversation_id
             AND h.id=NEW.quoted_message_id AND h.sequence+1=NEW.sequence AND h.body ~ '^文件接力[：:]')
       ),false)) OR NEW.tool IS NOT NULL OR NEW.poll IS NOT NULL OR NEW.delivery_recipient_id IS NOT NULL THEN
        RAISE EXCEPTION USING ERRCODE='PDE01',MESSAGE='DE_GROUP_BASELINE_REQUIRED';
    END IF;
    IF EXISTS (SELECT 1 FROM de_group_seats WHERE company_id=NEW.company_id
               AND conversation_id=NEW.conversation_id AND employee=NEW.author_id) THEN
        d:=current_setting('weyde.group_draft',true)::jsonb;
        r:=current_setting('weyde.group_roster_draft',true)::jsonb;
        IF EXISTS (SELECT 1 FROM de_group_chain c WHERE c.company_id=NEW.company_id AND c.conversation_id=NEW.conversation_id
            AND c.root=NEW.quoted_message_id AND c.author=NEW.author_id AND c.reply=current_setting('weyde.continuation',true)) THEN
            RETURN NEW;
        END IF;
        INSERT INTO de_group_chain SELECT NEW.company_id, NEW.conversation_id, NEW.quoted_message_id, NEW.id,
          NEW.author_id, (d->>3)::uuid, c.revision, (r->>4)::uuid FROM de_group_clock c WHERE
          c.company_id=NEW.company_id AND c.conversation_id=NEW.conversation_id
          AND EXISTS(SELECT 1 FROM messages m WHERE m.company_id=c.company_id AND m.conversation_id=c.conversation_id
                     AND m.id=NEW.quoted_message_id AND m.sequence<NEW.sequence)
          ;
    END IF;
    RETURN NEW;
END; $$;
