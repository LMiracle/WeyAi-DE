-- Downstream candidate only. Apply in one transaction after the pinned Cumora schema.
-- New groups acquire their first revision on their first message. Existing groups are seeded.
BEGIN;
CREATE TABLE de_group_clock (
    company_id text NOT NULL,
    conversation_id text NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    revision uuid NOT NULL DEFAULT gen_random_uuid(),
    PRIMARY KEY (company_id, conversation_id)
);
-- Serialize migration with any in-flight writer before seeding or enabling the guard.
LOCK TABLE messages IN SHARE ROW EXCLUSIVE MODE;
INSERT INTO de_group_clock(company_id, conversation_id)
    SELECT company_id, id FROM conversations WHERE kind = 'group';

CREATE FUNCTION de_group_message_clock() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    tenant text;
    room text;
    current_group boolean;
    ctx jsonb;
BEGIN
    IF TG_OP = 'DELETE' THEN tenant := OLD.company_id; room := OLD.conversation_id;
    ELSE tenant := NEW.company_id; room := NEW.conversation_id; END IF;
    IF TG_OP = 'UPDATE' AND (OLD.company_id, OLD.conversation_id) IS DISTINCT FROM (NEW.company_id, NEW.conversation_id) THEN
        RAISE EXCEPTION 'DE_MESSAGE_ROOM_IMMUTABLE';
    END IF;
    SELECT kind = 'group' INTO current_group FROM conversations WHERE id = room AND company_id = tenant;
    IF current_group IS NOT TRUE THEN RETURN NULL; END IF;

    IF TG_OP = 'INSERT' AND NEW.kind = 'text' AND EXISTS (
        SELECT 1 FROM participants WHERE company_id = tenant AND id = NEW.author_id AND kind = 'agent'
    ) THEN
        -- Only a server writer can supply this LOCAL setting on its transaction/connection.
        -- This is a concurrency precondition, not a substitute for caller or membership authorization.
        ctx := NULLIF(current_setting('weyde.group_draft', true), '')::jsonb;
        IF ctx IS NULL OR jsonb_typeof(ctx) <> 'array' OR jsonb_array_length(ctx) <> 4 OR
           ctx->>0 IS DISTINCT FROM tenant OR ctx->>1 IS DISTINCT FROM room OR
           ctx->>2 IS DISTINCT FROM NEW.author_id OR ctx->>3 IS NULL THEN
            RAISE EXCEPTION USING ERRCODE='PDE01', MESSAGE='DE_GROUP_BASELINE_REQUIRED';
        END IF;
        UPDATE de_group_clock SET revision = gen_random_uuid()
            WHERE company_id = tenant AND conversation_id = room AND revision::text = ctx->>3;
        IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='PDE02', MESSAGE='DE_GROUP_CHANGED'; END IF;
    ELSE
        -- Includes human corrections, edits and deletes irrespective of thread and command.
        INSERT INTO de_group_clock(company_id, conversation_id) VALUES (tenant,room)
            ON CONFLICT (company_id, conversation_id) DO UPDATE SET revision=excluded.revision;
    END IF;
    RETURN NULL;
END;
$$;
-- AFTER ROW sees only actual changes (not INSERT ... ON CONFLICT DO NOTHING).
-- Raising here rolls the message, revision, sequence claim and transaction back together.
CREATE TRIGGER de_group_message_clock_after AFTER INSERT OR UPDATE OR DELETE ON messages
    FOR EACH ROW EXECUTE FUNCTION de_group_message_clock();
COMMIT;
