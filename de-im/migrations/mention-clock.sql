-- Explicit group mentions have their own message revision. Keep the room clock for ordinary turns.
BEGIN;
CREATE TABLE IF NOT EXISTS de_mention_clock (
 company_id text NOT NULL, conversation_id text NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
 origin text NOT NULL, revision uuid NOT NULL DEFAULT gen_random_uuid(), PRIMARY KEY(company_id,conversation_id,origin)
);
CREATE OR REPLACE FUNCTION de_track_mention() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP<>'INSERT' THEN
   DELETE FROM de_mention_clock WHERE company_id=OLD.company_id AND conversation_id=OLD.conversation_id AND origin=OLD.id;
 END IF;
 IF TG_OP<>'DELETE' AND NEW.kind='text' AND NEW.body ~ '^[[:space:]]*@' AND NEW.quoted_message_id IS NULL AND NEW.delivery_recipient_id IS NULL
 AND EXISTS(SELECT 1 FROM conversations WHERE company_id=NEW.company_id AND id=NEW.conversation_id AND kind='group')
 AND EXISTS(SELECT 1 FROM participants WHERE company_id=NEW.company_id AND id=NEW.author_id AND kind='human') THEN
   INSERT INTO de_mention_clock(company_id,conversation_id,origin) VALUES(NEW.company_id,NEW.conversation_id,NEW.id);
 END IF;
 RETURN NULL;
END; $$;
DROP TRIGGER IF EXISTS de_track_mention_after ON messages;
CREATE TRIGGER de_track_mention_after AFTER INSERT OR UPDATE OR DELETE ON messages FOR EACH ROW EXECUTE FUNCTION de_track_mention();
CREATE OR REPLACE FUNCTION de_team_compatible(tenant text, room text, origin text, seq integer, worker text,
                                  expected text, members text, answer text) RETURNS text LANGUAGE plpgsql AS $$
DECLARE actual text;
BEGIN
 SELECT revision::text INTO actual FROM de_group_clock WHERE company_id=tenant AND conversation_id=room FOR UPDATE;
 IF actual IS NULL OR NOT EXISTS (SELECT 1 FROM de_group_seats WHERE company_id=tenant
    AND conversation_id=room AND employee=worker FOR SHARE) THEN RETURN NULL; END IF;
 IF EXISTS(SELECT 1 FROM de_group_chain c WHERE c.company_id=tenant AND c.conversation_id=room AND c.root=origin AND c.author=worker) THEN RETURN NULL; END IF;
 IF EXISTS(SELECT 1 FROM de_mention_clock mc WHERE mc.company_id=tenant AND mc.conversation_id=room AND mc.origin=de_team_compatible.origin AND mc.revision::text=expected FOR SHARE) THEN RETURN actual; END IF;
 IF de_sibling_chain(tenant,room,origin,seq,worker,expected,members,actual) THEN RETURN actual; END IF;
 RETURN NULL;
END; $$;
COMMIT;
