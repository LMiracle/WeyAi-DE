-- Opt-in after group-clock.sql + group-roster-clock.sql. Do not install on legacy-only writers.
BEGIN;
LOCK TABLE messages IN SHARE ROW EXCLUSIVE MODE;
CREATE FUNCTION de_require_group_reply_roster() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE ctx jsonb; expected text;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM conversations WHERE id=NEW.conversation_id AND company_id=NEW.company_id AND kind='group')
       OR NOT EXISTS (SELECT 1 FROM participants WHERE id=NEW.author_id AND company_id=NEW.company_id AND kind='agent') THEN RETURN NEW; END IF;
    ctx:=NULLIF(current_setting('weyde.group_roster_draft',true),'')::jsonb;
    IF ctx IS NULL OR jsonb_typeof(ctx)<>'array' OR jsonb_array_length(ctx)<>5 OR
       ctx->>0 IS DISTINCT FROM NEW.company_id OR ctx->>1 IS DISTINCT FROM NEW.conversation_id OR
       ctx->>2 IS DISTINCT FROM NEW.author_id OR NEW.quoted_message_id IS NULL OR ctx->>3 IS DISTINCT FROM NEW.quoted_message_id OR
       jsonb_typeof(ctx->4) IS DISTINCT FROM 'string' THEN
        RAISE EXCEPTION USING ERRCODE='PDE01', MESSAGE='DE_GROUP_BASELINE_REQUIRED';
    END IF;
    expected:=ctx->>4;
    -- FOR SHARE serializes roster changes even when a normal membership operation has no net
    -- visible effect. Under READ COMMITTED, a waiter rechecks the predicate after the updater.
    PERFORM 1 FROM de_group_roster_clock WHERE company_id=NEW.company_id AND conversation_id=NEW.conversation_id AND revision::text=expected FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='PDE03', MESSAGE='DE_GROUP_ROSTER_CHANGED'; END IF;
    PERFORM 1 FROM conversation_members WHERE company_id=NEW.company_id AND conversation_id=NEW.conversation_id AND participant_id=NEW.author_id FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='PDE03', MESSAGE='DE_GROUP_ROSTER_CHANGED'; END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER de_group_roster_before_reply BEFORE INSERT ON messages FOR EACH ROW WHEN(NEW.kind='text') EXECUTE FUNCTION de_require_group_reply_roster();
COMMIT;
