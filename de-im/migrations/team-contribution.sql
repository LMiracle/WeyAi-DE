-- Only on the disposable D4 workspace, after the two version guards.
-- A proof describes exactly one transition (original -> first contribution).
-- Any change/deletion, including an edit reverted to identical text, breaks the chain.
BEGIN;
CREATE TABLE de_team_first (
    company_id text NOT NULL, conversation_id text NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    root text NOT NULL, reply text NOT NULL, author text NOT NULL,
    before_message uuid NOT NULL, after_message uuid NOT NULL, roster uuid NOT NULL,
    PRIMARY KEY(company_id,conversation_id,root)
);
CREATE FUNCTION de_team_capture() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE d jsonb; r jsonb;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM conversations WHERE company_id=NEW.company_id AND id=NEW.conversation_id AND kind='group')
       OR NOT EXISTS (SELECT 1 FROM participants WHERE company_id=NEW.company_id AND id=NEW.author_id AND kind='agent') THEN RETURN NEW; END IF;
    IF TG_OP<>'INSERT' OR NEW.kind IS DISTINCT FROM 'text' OR NEW.attachment IS NOT NULL OR
       COALESCE(NEW.attachments,'[]'::jsonb)<>'[]'::jsonb OR NEW.tool IS NOT NULL OR NEW.poll IS NOT NULL OR NEW.delivery_recipient_id IS NOT NULL THEN
        RAISE EXCEPTION USING ERRCODE='PDE01',MESSAGE='DE_GROUP_BASELINE_REQUIRED';
    END IF;
    IF NEW.company_id='A' AND ((NEW.author_id='A-sales' AND NEW.body ~ '^本周销售额[0-9]+元。$') OR
        (NEW.author_id='A-finance' AND NEW.body ~ '^本周退款额[0-9]+元。$')) THEN
        d:=current_setting('weyde.group_draft',true)::jsonb;
        r:=current_setting('weyde.group_roster_draft',true)::jsonb;
        INSERT INTO de_team_first SELECT NEW.company_id, NEW.conversation_id, NEW.quoted_message_id, NEW.id,
          NEW.author_id, (d->>3)::uuid, c.revision, (r->>4)::uuid FROM de_group_clock c WHERE
          c.company_id=NEW.company_id AND c.conversation_id=NEW.conversation_id
          AND EXISTS(SELECT 1 FROM messages m WHERE m.company_id=c.company_id AND m.conversation_id=c.conversation_id
                     AND m.id=NEW.quoted_message_id AND m.sequence=NEW.sequence-1)
          ON CONFLICT DO NOTHING;
    END IF;
    RETURN NEW;
END; $$;
-- PostgreSQL's alphabetical AFTER trigger order places this after the message clock.
CREATE TRIGGER de_team_capture_after AFTER INSERT OR UPDATE ON messages FOR EACH ROW EXECUTE FUNCTION de_team_capture();

CREATE FUNCTION de_team_compatible(tenant text, room text, origin text, seq integer, worker text,
                                  expected text, members text, answer text) RETURNS text LANGUAGE plpgsql AS $$
DECLARE actual text;
BEGIN
    SELECT revision::text INTO actual FROM de_group_clock WHERE company_id=tenant AND conversation_id=room FOR UPDATE;
    IF actual IS NULL OR tenant<>'A' OR worker NOT IN ('A-sales','A-finance') THEN RETURN NULL; END IF;
    IF NOT EXISTS(SELECT 1 FROM messages n WHERE n.company_id=tenant AND n.conversation_id=room AND n.sequence>seq) THEN
        RETURN CASE WHEN expected=actual THEN expected END;
    END IF;
    IF NOT ((worker='A-sales' AND answer ~ '^本周销售额[0-9]+元。$') OR
            (worker='A-finance' AND answer ~ '^本周退款额[0-9]+元。$')) THEN RETURN NULL; END IF;
    IF EXISTS(SELECT 1 FROM de_team_first f JOIN messages n ON n.company_id=f.company_id AND n.conversation_id=f.conversation_id AND n.id=f.reply
      WHERE f.company_id=tenant AND f.conversation_id=room AND f.root=origin AND f.author<>worker
        AND f.after_message::text=actual AND expected IN (actual,f.before_message::text) AND f.roster::text=members
        AND n.author_id=f.author AND n.quoted_message_id=origin AND n.sequence=seq+1
        AND NOT EXISTS(SELECT 1 FROM messages m WHERE m.company_id=tenant AND m.conversation_id=room AND m.sequence>n.sequence)) THEN
        RETURN actual;
    END IF;
    RETURN NULL;
END; $$;
COMMIT;
