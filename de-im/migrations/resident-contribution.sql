-- Resident group collaboration, isolated workspace only, after the two version guards.
-- Each transition records a single same-root native contribution.
-- Any change/deletion, including an edit reverted to identical text, breaks the chain.
BEGIN;
CREATE TABLE de_group_seats (
    company_id text NOT NULL, conversation_id text NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    employee text NOT NULL, PRIMARY KEY(company_id,conversation_id,employee)
);
CREATE TABLE de_group_chain (
    company_id text NOT NULL, conversation_id text NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    root text NOT NULL, reply text NOT NULL, author text NOT NULL,
    before_message uuid NOT NULL, after_message uuid NOT NULL, roster uuid NOT NULL,
    PRIMARY KEY(company_id,conversation_id,root,author),
    UNIQUE(company_id,conversation_id,root,after_message)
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
    IF EXISTS (SELECT 1 FROM de_group_seats WHERE company_id=NEW.company_id
               AND conversation_id=NEW.conversation_id AND employee=NEW.author_id) THEN
        d:=current_setting('weyde.group_draft',true)::jsonb;
        r:=current_setting('weyde.group_roster_draft',true)::jsonb;
        INSERT INTO de_group_chain SELECT NEW.company_id, NEW.conversation_id, NEW.quoted_message_id, NEW.id,
          NEW.author_id, (d->>3)::uuid, c.revision, (r->>4)::uuid FROM de_group_clock c WHERE
          c.company_id=NEW.company_id AND c.conversation_id=NEW.conversation_id
          AND EXISTS(SELECT 1 FROM messages m WHERE m.company_id=c.company_id AND m.conversation_id=c.conversation_id
                     AND m.id=NEW.quoted_message_id AND m.sequence<NEW.sequence)
          ;
    END IF;
    RETURN NEW;
END; $$;
-- PostgreSQL's alphabetical AFTER trigger order places this after the message clock.
CREATE TRIGGER de_team_capture_after AFTER INSERT OR UPDATE ON messages FOR EACH ROW EXECUTE FUNCTION de_team_capture();

-- A valid suffix consists only of contiguous sibling commits from the
-- same original. A new human message, edited row or membership change breaks it.
CREATE FUNCTION de_sibling_chain(tenant text, room text, origin text, seq integer,
    worker text, expected text, members text, actual text) RETURNS boolean
LANGUAGE plpgsql STABLE AS $$
DECLARE previous text; hit boolean:=false; pos integer:=seq; item record;
BEGIN
    IF actual IS NULL OR members IS NULL OR expected IS NULL OR origin IS NULL THEN RETURN false; END IF;
    FOR item IN SELECT m.sequence,m.author_id,c.before_message::text AS prior,c.after_message::text AS following
        FROM messages m LEFT JOIN de_group_chain c ON c.company_id=m.company_id AND c.conversation_id=m.conversation_id
        AND c.root=origin AND c.reply=m.id AND c.author=m.author_id AND c.roster::text=members AND m.quoted_message_id=origin
        WHERE m.company_id=tenant AND m.conversation_id=room AND m.sequence>seq ORDER BY m.sequence LIMIT 3 LOOP
        pos:=pos+1;
        IF pos>seq+2 OR item.sequence<>pos OR item.prior IS NULL OR item.author_id=worker OR
           (previous IS NOT NULL AND previous<>item.prior) THEN RETURN false; END IF;
        hit:=hit OR expected=item.prior;
        previous:=item.following;
    END LOOP;
    RETURN (previous IS NULL OR previous=actual) AND (hit OR expected=actual);
END; $$;

CREATE FUNCTION de_team_compatible(tenant text, room text, origin text, seq integer, worker text,
                                  expected text, members text, answer text) RETURNS text LANGUAGE plpgsql AS $$
DECLARE actual text;
BEGIN
    SELECT revision::text INTO actual FROM de_group_clock WHERE company_id=tenant AND conversation_id=room FOR UPDATE;
    IF actual IS NULL OR NOT EXISTS (SELECT 1 FROM de_group_seats WHERE company_id=tenant
        AND conversation_id=room AND employee=worker FOR SHARE) THEN RETURN NULL; END IF;
    IF de_sibling_chain(tenant,room,origin,seq,worker,expected,members,actual) THEN RETURN actual; END IF;
    RETURN NULL;
END; $$;
COMMIT;