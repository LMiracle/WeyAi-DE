-- Experimental, opt-in only for a dedicated test database. Do not install on a shared service.
-- No public release/reset operation. Authority roles, IM integration and remaining writer coverage
-- must be proven before using this as one input to a host stop proof.
BEGIN;
CREATE SCHEMA de_guard;
REVOKE ALL ON SCHEMA de_guard FROM PUBLIC;
CREATE TABLE de_guard.seats (
    workspace text PRIMARY KEY,
    employee text, device text, room text, recipient text, request_id text, grant_id text,
    armed_at timestamptz,
    CHECK ((armed_at IS NULL AND num_nonnulls(employee,device,room,recipient,request_id,grant_id)=0) OR
           (armed_at IS NOT NULL AND num_nonnulls(employee,device,room,recipient,request_id,grant_id)=6)),
    CHECK(request_id IS NULL OR request_id ~ '^[0-9a-f]{32}$'),
    CHECK(grant_id IS NULL OR grant_id ~ '^[0-9a-f]{32}$'),
    UNIQUE(request_id), UNIQUE(grant_id)
);
REVOKE ALL ON de_guard.seats FROM PUBLIC;

CREATE FUNCTION de_guard.acquire(ws text, emp text, dev text, dm text, rid text, gid text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE current_guard de_guard.seats%ROWTYPE; human text;
BEGIN
    IF ws IS NULL OR emp IS NULL OR dev IS NULL OR dm IS NULL OR rid IS NULL OR gid IS NULL
       OR (SELECT bool_or(v !~ '^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$') FROM unnest(ARRAY[ws,emp,dev,dm]) AS a(v))
       OR rid !~ '^[0-9a-f]{32}$' OR gid !~ '^[0-9a-f]{32}$' THEN
        RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='DE_INVALID_BINDING';
    END IF;
    -- Conflicts with every existing writer's transaction-length FOR SHARE lock.
    SELECT * INTO STRICT current_guard FROM de_guard.seats WHERE workspace=ws FOR UPDATE NOWAIT;
    IF current_guard.armed_at IS NOT NULL THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='DE_GUARD_ALREADY_ARMED'; END IF;
    IF NOT EXISTS(SELECT FROM public.computers WHERE company_id=ws AND id=dev AND kind IN ('local','vps') AND revoked_at IS NULL AND credential_hash IS NOT NULL)
       OR (SELECT count(*) FROM public.participants WHERE company_id=ws AND computer_id=dev)<>1
       OR NOT EXISTS(SELECT FROM public.participants WHERE company_id=ws AND id=emp AND computer_id=dev AND kind='agent' AND departed_at IS NULL)
       OR NOT EXISTS(SELECT FROM public.conversations WHERE company_id=ws AND id=dm AND kind='direct')
       OR (SELECT count(*) FROM public.conversation_members WHERE company_id=ws AND conversation_id=dm)<>2
       OR NOT EXISTS(SELECT FROM public.conversation_members WHERE company_id=ws AND conversation_id=dm AND participant_id=emp)
       THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='DE_GUARD_PLACEMENT'; END IF;
    SELECT p.id INTO STRICT human FROM public.conversation_members cm
      JOIN public.participants p ON (p.company_id,p.id)=(cm.company_id,cm.participant_id)
      WHERE cm.company_id=ws AND cm.conversation_id=dm AND p.kind='human' AND p.departed_at IS NULL;
    UPDATE de_guard.seats SET employee=emp,device=dev,room=dm,recipient=human,request_id=rid,grant_id=gid,armed_at=clock_timestamp() WHERE workspace=ws;
    RETURN TRUE;
END $$;
REVOKE ALL ON FUNCTION de_guard.acquire(text,text,text,text,text,text) FROM PUBLIC;

CREATE FUNCTION de_guard.check_write() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE a jsonb; b jsonb; ws text; g de_guard.seats%ROWTYPE;
BEGIN
    IF TG_OP<>'INSERT' THEN a=to_jsonb(OLD); END IF;
    IF TG_OP<>'DELETE' THEN b=to_jsonb(NEW); END IF;
    -- Cross-workspace moves must pass BOTH guards, including the destination. Consistent lock order.
    FOR ws IN SELECT DISTINCT x FROM unnest(ARRAY[a->>'company_id',b->>'company_id']) t(x) WHERE x IS NOT NULL ORDER BY x LOOP
        SELECT * INTO g FROM de_guard.seats WHERE workspace=ws FOR SHARE;
        IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='DE_WORKSPACE_NOT_REGISTERED'; END IF;
        IF g.armed_at IS NULL THEN
            IF session_user='de_retire_worker' THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='DE_NO_PERMIT'; END IF;
            CONTINUE;
        END IF;
        -- Keep unrelated employees working. For moves, protect both the old and new identities.
        -- Evaluate both endpoints conservatively even across workspaces; never allow a move into this seat.
        IF session_user <> 'de_retire_worker' AND NOT EXISTS (
            SELECT FROM unnest(ARRAY[a,b]) AS sides(v) WHERE v->>'company_id'=g.workspace AND
             CASE TG_TABLE_NAME
              WHEN 'computers' THEN v->>'id'=g.device
              WHEN 'participants' THEN v->>'id' IN(g.employee,g.recipient) OR v->>'computer_id'=g.device
              WHEN 'conversations' THEN v->>'id'=g.room
              WHEN 'conversation_members' THEN v->>'conversation_id'=g.room OR v->>'participant_id'=g.employee
              WHEN 'messages' THEN v->>'conversation_id'=g.room
              ELSE true
             END) THEN CONTINUE; END IF;
        -- An application connection cannot manufacture this session_user via a SET or request field.
        IF session_user='de_retire_worker' AND TG_OP='UPDATE'
           AND current_setting('de_retire.request_id',true)=g.request_id AND current_setting('de_retire.grant_id',true)=g.grant_id
           AND a->>'company_id'=ws AND b->>'company_id'=ws THEN
            IF TG_TABLE_NAME='computers' AND a->>'id'=g.device AND a->>'kind' IN ('local','vps')
               AND a->>'revoked_at' IS NULL AND a->>'credential_hash' IS NOT NULL
               AND b->>'revoked_at' IS NOT NULL AND b->>'credential_hash' IS NULL AND b->>'status'='offline'
               AND a-ARRAY['revoked_at','credential_hash','status']=b-ARRAY['revoked_at','credential_hash','status'] THEN CONTINUE; END IF;
            IF TG_TABLE_NAME='participants' AND a->>'id'=g.employee AND a->>'kind'='agent' AND a->>'computer_id'=g.device
               AND a->>'departed_at' IS NULL AND b->>'departed_at' IS NOT NULL AND b->>'status'='resting'
               AND b->>'status_updated_at' IS NOT NULL AND a-ARRAY['departed_at','status','status_updated_at']=b-ARRAY['departed_at','status','status_updated_at']
               AND EXISTS(SELECT FROM public.computers WHERE company_id=ws AND id=g.device AND revoked_at IS NOT NULL AND credential_hash IS NULL AND status='offline') THEN CONTINUE; END IF;
        END IF;
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='DE_WORKSPACE_WRITES_FENCED';
    END LOOP;
    IF TG_OP='DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION de_guard.check_write() FROM PUBLIC;
CREATE TRIGGER de_retire_guard BEFORE INSERT OR UPDATE OR DELETE ON public.participants FOR EACH ROW EXECUTE FUNCTION de_guard.check_write();
CREATE TRIGGER de_retire_guard BEFORE INSERT OR UPDATE OR DELETE ON public.computers FOR EACH ROW EXECUTE FUNCTION de_guard.check_write();
CREATE TRIGGER de_retire_guard BEFORE INSERT OR UPDATE OR DELETE ON public.conversations FOR EACH ROW EXECUTE FUNCTION de_guard.check_write();
CREATE TRIGGER de_retire_guard BEFORE INSERT OR UPDATE OR DELETE ON public.conversation_members FOR EACH ROW EXECUTE FUNCTION de_guard.check_write();
CREATE TRIGGER de_retire_guard BEFORE INSERT OR UPDATE OR DELETE ON public.messages FOR EACH ROW EXECUTE FUNCTION de_guard.check_write();
COMMIT;
