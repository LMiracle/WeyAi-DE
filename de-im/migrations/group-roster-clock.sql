-- Optional candidate-observation migration. Install in an approved isolated DB only.
BEGIN;
LOCK TABLE conversation_members IN SHARE ROW EXCLUSIVE MODE;
CREATE TABLE de_group_roster_clock(company_id text NOT NULL, conversation_id text NOT NULL REFERENCES conversations(id) ON DELETE CASCADE, revision uuid NOT NULL DEFAULT gen_random_uuid(), PRIMARY KEY(company_id,conversation_id));
INSERT INTO de_group_roster_clock(company_id,conversation_id) SELECT company_id,id FROM conversations WHERE kind='group';
CREATE FUNCTION de_group_roster_changed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP<>'INSERT' THEN
        INSERT INTO de_group_roster_clock(company_id,conversation_id)
          SELECT company_id,id FROM conversations WHERE company_id=OLD.company_id AND id=OLD.conversation_id AND kind='group'
          ON CONFLICT(company_id,conversation_id) DO UPDATE SET revision=gen_random_uuid();
    END IF;
    IF TG_OP<>'DELETE' THEN
        INSERT INTO de_group_roster_clock(company_id,conversation_id)
          SELECT company_id,id FROM conversations WHERE company_id=NEW.company_id AND id=NEW.conversation_id AND kind='group'
          ON CONFLICT(company_id,conversation_id) DO UPDATE SET revision=gen_random_uuid();
    END IF;
    RETURN NULL;
END; $$;
CREATE TRIGGER de_group_roster_after AFTER INSERT OR UPDATE OR DELETE ON conversation_members FOR EACH ROW EXECUTE FUNCTION de_group_roster_changed();
COMMIT;
