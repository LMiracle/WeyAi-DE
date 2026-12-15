-- Fixture-only. Run as the isolated migration owner, after guard.sql and targeted pairing DDL.
BEGIN;
CREATE SCHEMA de_native;
REVOKE ALL ON SCHEMA de_native FROM PUBLIC;
CREATE TABLE de_native.lease (
  workspace text PRIMARY KEY REFERENCES de_guard.seats(workspace),
  actor text NOT NULL, recipient text NOT NULL, instance text NOT NULL,
  pair_request text NOT NULL, assignment text NOT NULL,
  manager_session text NOT NULL, owner_session text NOT NULL,
  proof_sha text NOT NULL, expires timestamptz NOT NULL,
  CHECK (actor <> recipient AND manager_session <> owner_session)
);
CREATE TABLE de_native.operation (
  workspace text REFERENCES de_native.lease(workspace),
  op text CHECK (op IN ('device','agent')),
  tx xid8 NOT NULL UNIQUE, backend integer NOT NULL,
  did_write boolean NOT NULL DEFAULT false, did_event boolean NOT NULL DEFAULT false,
  assignment_before text, assignment_after text, final_row_sha256 text,
  PRIMARY KEY (workspace,op)
);

-- Identity pins are checked while the workspace gate excludes competing writers.
CREATE FUNCTION de_native.check_pins(ws text) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT EXISTS (
   SELECT FROM de_native.lease l JOIN de_guard.seats g USING (workspace)
   JOIN public.companies c ON c.id=ws AND c.owner_user_id=l.actor
   JOIN public.de_employee_targeted_pair b ON (b.company_id,b.employee_id,b.computer_id,b.owner_id,b.actor_id,b.instance,b.request_id)
     = (ws,g.employee,g.device,l.recipient,l.actor,l.instance,l.pair_request)
   JOIN public.participants p ON (p.company_id,p.id,p.computer_id)=(ws,g.employee,g.device)
      AND ((p.departed_at IS NULL AND p.runtime_assignment_id=l.assignment) OR
           (p.departed_at IS NOT NULL AND EXISTS(SELECT FROM de_native.operation op WHERE
             op.workspace=ws AND op.op='agent' AND op.did_write AND op.did_event
             AND op.assignment_before=l.assignment AND op.assignment_after=p.runtime_assignment_id
             AND op.final_row_sha256=encode(sha256(convert_to(to_jsonb(p)::text,'UTF8')),'hex'))))
   JOIN public.computers d ON (d.company_id,d.id,d.kind,d.owner_user_id)=(ws,g.device,'local',l.recipient)
   WHERE l.workspace=ws AND g.recipient=l.recipient AND l.expires>clock_timestamp()
     AND (SELECT count(*) FROM public.participants WHERE company_id=ws AND computer_id=g.device)=1
     AND (SELECT count(*) FROM public.conversation_members WHERE company_id=ws AND participant_id=g.employee)=1
     AND NOT EXISTS (SELECT FROM public.conversation_members cm
       JOIN public.conversations cv ON (cv.company_id,cv.id)=(cm.company_id,cm.conversation_id)
       WHERE cm.company_id=ws AND cm.participant_id=g.employee AND cv.kind<>'direct')
     AND NOT EXISTS (SELECT FROM (VALUES(l.actor,l.manager_session,'owner'),(l.recipient,l.owner_session,'member')) AS pin(usr,tok,role)
       WHERE NOT EXISTS (SELECT FROM public.sessions s JOIN public.users u ON u.id=s.user_id
         JOIN public.company_members m ON (m.company_id,m.user_id)=(ws,u.id)
         JOIN public.participants h ON (h.company_id,h.id)=(ws,u.id)
         WHERE (s.token_hash,s.user_id,m.role)=(pin.tok,pin.usr,pin.role) AND h.kind='human' AND h.departed_at IS NULL
           AND u.suspended_at IS NULL AND u.deleted_at IS NULL AND NOT u.is_admin
           AND s.expires_at>clock_timestamp() AND s.last_used_at>clock_timestamp()-interval '14 days'))
 )
$$;

CREATE FUNCTION de_native.arm(ws text, emp text, dev text, dm text, rid text, gid text, actor text,
 owner_id text, instance text, pair_req text, assignment text, actor_session text, owner_session text, proof text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
  IF proof IS NULL OR proof !~ '^[0-9a-f]{64}$' THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='DE_BAD_PROOF'; END IF;
  -- Refuse an unreviewed BEFORE UPDATE producer on the protected row. Trusted DDL owner must stay isolated.
  IF NOT EXISTS (SELECT FROM pg_trigger tr JOIN pg_proc fn ON fn.oid=tr.tgfoid
       WHERE tr.tgrelid='public.participants'::regclass AND tr.tgname='participants_runtime_assignment_rotation'
         AND tr.tgenabled IN ('O','A') AND tr.tgtype=19 AND tr.tgqual IS NULL AND fn.pronamespace='public'::regnamespace
         AND fn.proname='rotate_participant_runtime_assignment_id' AND fn.prolang=(SELECT oid FROM pg_language WHERE lanname='plpgsql')
         AND encode(sha256(convert_to(fn.prosrc,'UTF8')),'hex')='7576e6a64a0efa0c626fa0eeeb379496adaab60ec861c1a69b3c72c37480c47a'
         AND (SELECT attnum FROM pg_attribute WHERE attrelid=tr.tgrelid AND attname='departed_at')=ANY(tr.tgattr))
     OR EXISTS (SELECT FROM pg_trigger WHERE tgrelid='public.participants'::regclass AND NOT tgisinternal
           AND (tgtype::int & 19)=19 AND tgenabled IN ('O','A') AND tgname NOT IN ('de_native_pins','de_retire_guard','participants_runtime_assignment_rotation')) THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='DE_NATIVE_ROTATION_SCHEMA';
  END IF;
  PERFORM de_guard.acquire(ws,emp,dev,dm,rid,gid);
  INSERT INTO de_native.lease VALUES (ws,actor,owner_id,instance,pair_req,assignment,actor_session,owner_session,
      encode(sha256(convert_to(proof,'UTF8')),'hex'),clock_timestamp()+interval '180 seconds');
  IF NOT de_native.check_pins(ws) THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='DE_NATIVE_PIN_MISMATCH'; END IF;
  RETURN true;
END $$;

CREATE FUNCTION de_native.enter(ws text, target text, actor_id text, operation text, rid text, gid text, proof text, auth_hash text)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE g de_guard.seats%ROWTYPE; l de_native.lease%ROWTYPE;
BEGIN
  SELECT * INTO g FROM de_guard.seats WHERE workspace=ws FOR SHARE;
  SELECT * INTO l FROM de_native.lease WHERE workspace=ws FOR UPDATE;
  IF session_user<>'de_retire_worker' OR g.armed_at IS NULL OR l.actor IS NULL
     OR (rid,gid,actor_id,auth_hash,encode(sha256(convert_to(proof,'UTF8')),'hex')) IS DISTINCT FROM
        (g.request_id,g.grant_id,l.actor,l.manager_session,l.proof_sha)
     OR target IS NULL OR operation IS NULL OR NOT (operation='device' AND target=g.device OR operation='agent' AND target=g.employee)
     OR NOT de_native.check_pins(ws)
     OR (operation='agent' AND NOT EXISTS (SELECT FROM de_native.operation WHERE workspace=ws AND op='device' AND did_write AND did_event))
  THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='DE_NATIVE_REFUSED'; END IF;
  INSERT INTO de_native.operation(workspace,op,tx,backend) VALUES(ws,operation,pg_current_xact_id(),pg_backend_pid());
  PERFORM set_config('de_retire.request_id',rid,true),set_config('de_retire.grant_id',gid,true);
END $$;

CREATE FUNCTION de_native.worker_write() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
  IF session_user <> 'de_retire_worker' THEN RETURN NEW; END IF;
  IF TG_ARGV[0]='agent' THEN
    -- AFTER UPDATE: guard.sql already verified NEW before the native rotation. Only the pinned
    -- trigger can assign a successor: the worker has no UPDATE privilege on that column.
    IF NEW.kind<>'agent' OR OLD.departed_at IS NOT NULL OR NEW.departed_at IS NULL
       OR NEW.status<>'resting' OR NEW.status_updated_at IS NULL OR NEW.runtime_assignment_id IS NULL
       OR NEW.runtime_assignment_id !~ '^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$'
       OR NEW.runtime_assignment_id=OLD.runtime_assignment_id
       OR (to_jsonb(NEW)-ARRAY['departed_at','status','status_updated_at','runtime_assignment_id']) IS DISTINCT FROM
          (to_jsonb(OLD)-ARRAY['departed_at','status','status_updated_at','runtime_assignment_id']) THEN
      RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='DE_NATIVE_ROTATION_INVALID';
    END IF;
    UPDATE de_native.operation o SET did_write=true, assignment_before=OLD.runtime_assignment_id,
      assignment_after=NEW.runtime_assignment_id,final_row_sha256=encode(sha256(convert_to(to_jsonb(NEW)::text,'UTF8')),'hex')
      FROM de_native.lease l JOIN de_guard.seats g USING(workspace)
      WHERE o.workspace=l.workspace AND o.tx=pg_current_xact_id() AND o.backend=pg_backend_pid()
        AND o.workspace=NEW.company_id AND o.op='agent' AND NOT o.did_write
        AND l.assignment=OLD.runtime_assignment_id AND g.employee=NEW.id AND g.device=NEW.computer_id;
  ELSE
    UPDATE de_native.operation SET did_write=true WHERE tx=pg_current_xact_id() AND backend=pg_backend_pid()
      AND workspace=NEW.company_id AND op='device' AND NOT did_write;
  END IF;
  IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='DE_NATIVE_TRANSACTION_REQUIRED'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER de_native_worker AFTER UPDATE ON public.computers FOR EACH ROW EXECUTE FUNCTION de_native.worker_write('device');
CREATE TRIGGER de_native_worker AFTER UPDATE ON public.participants FOR EACH ROW EXECUTE FUNCTION de_native.worker_write('agent');

-- Only native event shape, only exactly once, and only after this transaction wrote its native row.
CREATE FUNCTION de_native.outbox() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE x jsonb; g de_guard.seats%ROWTYPE; stage text; expected jsonb; ws text;
BEGIN
  IF session_user='de_retire_worker' THEN
    SELECT o.op,o.workspace INTO stage,ws FROM de_native.operation o
      WHERE o.tx=pg_current_xact_id() AND o.backend=pg_backend_pid() AND o.did_write AND NOT o.did_event;
    SELECT * INTO g FROM de_guard.seats WHERE workspace=ws;
    IF stage='device' THEN expected=jsonb_build_object('type','computers.status','computerId',g.device,'status','offline','companyId',ws,'deliveryId',NEW.id);
    ELSIF stage='agent' THEN expected=jsonb_build_object('type','participants.roster_changed','kind','departed','companyId',ws,'participantId',g.employee,'deliveryId',NEW.id);
    END IF;
    IF TG_OP<>'INSERT' OR expected IS NULL OR NEW.channel<>'cumora:status' OR NEW.payload IS DISTINCT FROM expected
       OR NEW.id !~ '^[a-f0-9-]{36}$' THEN
      RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='DE_NATIVE_WRONG_EVENT'; END IF;
    UPDATE de_native.operation SET did_event=true WHERE tx=pg_current_xact_id();
    RETURN NEW;
  END IF;
  FOR x IN SELECT v FROM unnest(ARRAY[CASE WHEN TG_OP<>'INSERT' THEN OLD.payload END,
                                      CASE WHEN TG_OP<>'DELETE' THEN NEW.payload END]) s(v) WHERE v IS NOT NULL LOOP
    SELECT * INTO g FROM de_guard.seats WHERE workspace=x->>'companyId' FOR SHARE;
    IF g.armed_at IS NOT NULL AND (x->>'computerId'=g.device OR x->>'participantId'=g.employee OR x->>'conversationId'=g.room) THEN
      RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='DE_NATIVE_EVENT_PROTECTED'; END IF;
  END LOOP;
  IF TG_OP='DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER de_native_event BEFORE INSERT OR UPDATE OR DELETE ON public.realtime_outbox
 FOR EACH ROW EXECUTE FUNCTION de_native.outbox();

CREATE FUNCTION de_native.complete() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
  IF NOT EXISTS (SELECT FROM de_native.operation WHERE tx=NEW.tx AND did_write AND did_event)
     OR NOT de_native.check_pins(NEW.workspace) THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='DE_NATIVE_INCOMPLETE'; END IF;
  RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER de_native_require_complete AFTER INSERT ON de_native.operation
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION de_native.complete();

-- Pin mutable dependencies absent from the five-table experiment. On session
-- touch, allow only last_used_at (native auth), never a token's security fields.
CREATE FUNCTION de_native.protect_pins() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE a jsonb; b jsonb; g record; x jsonb; ws text;
BEGIN
  IF TG_OP<>'INSERT' THEN a=to_jsonb(OLD); END IF;
  IF TG_OP<>'DELETE' THEN b=to_jsonb(NEW); END IF;
  FOR ws IN SELECT d.workspace FROM de_guard.seats d WHERE
    CASE WHEN TG_TABLE_NAME IN ('users','sessions') THEN true
    WHEN TG_TABLE_NAME='companies' THEN d.workspace IN(a->>'id',b->>'id')
    ELSE d.workspace IN(a->>'company_id',b->>'company_id') END ORDER BY d.workspace FOR SHARE LOOP
    SELECT s.employee,s.recipient,l.actor INTO g FROM de_guard.seats s JOIN de_native.lease l USING(workspace) WHERE s.workspace=ws;
    IF NOT FOUND THEN CONTINUE; END IF;
    FOR x IN SELECT v FROM unnest(ARRAY[a,b]) t(v) WHERE v IS NOT NULL LOOP
      IF (CASE TG_TABLE_NAME
        WHEN 'companies' THEN x->>'id'=ws
        WHEN 'company_members' THEN x->>'company_id'=ws AND x->>'user_id' IN(g.recipient,g.actor)
        WHEN 'participants' THEN x->>'company_id'=ws AND x->>'id'=g.actor
        WHEN 'users' THEN x->>'id' IN(g.recipient,g.actor)
        WHEN 'sessions' THEN x->>'user_id' IN(g.recipient,g.actor) AND NOT (TG_OP='UPDATE' AND
           a-'last_used_at'=b-'last_used_at' AND (b->>'last_used_at')::timestamptz >= (a->>'last_used_at')::timestamptz)
        ELSE x->>'company_id'=ws AND x->>'employee_id'=g.employee END)
      THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='DE_NATIVE_AUTHORITY_PROTECTED'; END IF;
    END LOOP;
  END LOOP;
  IF TG_OP='DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END $$;
DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['companies','company_members','participants','users','sessions','de_employee_targeted_pair','de_employee_prior_placement'] LOOP
    EXECUTE format('CREATE TRIGGER de_native_pins BEFORE INSERT OR UPDATE OR DELETE ON public.%I FOR EACH ROW EXECUTE FUNCTION de_native.protect_pins()',t);
  END LOOP;
END $$;

REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA de_native FROM PUBLIC;
GRANT USAGE ON SCHEMA de_native TO de_retire_worker, de_native_issuer;
GRANT EXECUTE ON FUNCTION de_native.enter(text,text,text,text,text,text,text,text) TO de_retire_worker;
GRANT EXECUTE ON FUNCTION de_native.arm(text,text,text,text,text,text,text,text,text,text,text,text,text,text) TO de_native_issuer;
GRANT SELECT (id,company_id,kind,revoked_at) ON public.computers TO de_retire_worker;
GRANT UPDATE (revoked_at,status,credential_hash) ON public.computers TO de_retire_worker;
GRANT SELECT (id,company_id,kind,departed_at) ON public.participants TO de_retire_worker;
GRANT UPDATE (departed_at,status,status_updated_at) ON public.participants TO de_retire_worker;
GRANT INSERT (id,channel,payload) ON public.realtime_outbox TO de_retire_worker;
COMMIT;
