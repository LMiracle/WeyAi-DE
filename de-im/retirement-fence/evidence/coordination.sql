-- Validation fixture only. Install as the isolated DB owner; never on shared Cumora.
BEGIN;
CREATE SCHEMA de_evidence;
REVOKE ALL ON SCHEMA de_evidence FROM PUBLIC;

CREATE TABLE de_evidence.origin (
  workspace text PRIMARY KEY REFERENCES de_guard.seats(workspace),
  lease_id text NOT NULL UNIQUE,
  epoch text NOT NULL UNIQUE,
  tenant text NOT NULL,
  snapshot_sha256 text NOT NULL,
  grant_sha256 text NOT NULL,
  action_sha256 text NOT NULL,
  realm_sha256 text NOT NULL,
  role_layout_sha256 text NOT NULL,
  admission_sha256 text NOT NULL,
  guard_tuple tid NOT NULL,
  native_tuple tid NOT NULL
);

-- A database name alone is not a realm. The cluster identifier, DB OID and
-- DB name must match independently enrolled values. Physical clones/failover
-- are not distinguished by this tuple; authenticated transport remains required.
CREATE FUNCTION de_evidence.realm() RETURNS text
LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
 SELECT encode(sha256(convert_to(jsonb_build_array(s.system_identifier::text,d.oid::text,d.datname)::text,'UTF8')),'hex')
 FROM pg_control_system() s CROSS JOIN pg_database d WHERE d.datname=current_database()
$$;

-- Catalog fingerprint to compare to the owner-reviewed initial install, not
-- a claim that listing catalog objects identifies every potential writer.
CREATE FUNCTION de_evidence.layout() RETURNS text
LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
 WITH watched AS (
   SELECT c.*,n.nspname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
   WHERE n.nspname IN ('public','de_guard','de_native','de_evidence')
 ), roles AS (
   SELECT * FROM pg_roles WHERE rolname IN ('de_native_app','de_retire_worker','de_native_issuer',
                                           'de_evidence_origin','de_evidence_capture')
 ), entries AS (
   SELECT 'relation' AS kind, w.oid AS id, jsonb_build_array(w.nspname,w.relname,w.relowner,w.relkind,
                             w.relacl,w.relrowsecurity,w.relforcerowsecurity,w.reloptions) AS item FROM watched w
   UNION ALL
   SELECT 'column', w.oid, jsonb_build_array(a.attnum,a.attname,a.atttypid,a.atttypmod,a.attnotnull,a.attisdropped,
                            a.attacl,a.attgenerated,d.adbin::text)
   FROM watched w JOIN pg_attribute a ON w.oid=a.attrelid AND a.attnum>0
   LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum
   UNION ALL
   SELECT 'rule', r.oid, jsonb_build_array(r.ev_enabled,pg_get_ruledef(r.oid))
   FROM pg_rewrite r JOIN watched w ON w.oid=r.ev_class
   UNION ALL
   SELECT 'policy', p.oid, to_jsonb(p) FROM pg_policy p JOIN watched w ON w.oid=p.polrelid
   UNION ALL
   SELECT 'trigger', t.oid, jsonb_build_array(t.tgenabled,t.tgfoid,pg_get_triggerdef(t.oid))
   FROM pg_trigger t JOIN watched w ON w.oid=t.tgrelid
   UNION ALL
   SELECT 'function', p.oid, jsonb_build_array(p.proowner,p.proacl,pg_get_functiondef(p.oid))
   FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
   WHERE n.nspname IN ('public','de_guard','de_native','de_evidence') AND p.prokind IN ('f','p','w')
   UNION ALL
   SELECT 'schema', n.oid, jsonb_build_array(n.nspname,n.nspowner,n.nspacl) FROM pg_namespace n
   WHERE n.nspname IN ('public','de_guard','de_native','de_evidence')
   UNION ALL
   SELECT 'role', r.oid, to_jsonb(r)-'rolpassword' FROM roles r
   UNION ALL
   SELECT 'membership', m.oid, to_jsonb(m) FROM pg_auth_members m JOIN roles r ON r.oid IN(m.member,m.roleid)
   UNION ALL
   SELECT 'database', d.oid, jsonb_build_array(d.datdba,d.datacl) FROM pg_database d WHERE d.datname=current_database()
 )
 SELECT CASE WHEN (SELECT count(*)=5 AND bool_and(rolcanlogin AND NOT (rolsuper OR rolcreaterole OR
                          rolcreatedb OR rolbypassrls OR rolreplication) AND
                          oid<>(SELECT datdba FROM pg_database WHERE datname=current_database())) FROM roles)
             AND NOT EXISTS(SELECT FROM pg_auth_members m JOIN roles r ON r.oid=m.member)
             AND current_setting('session_replication_role')='origin'
        THEN encode(sha256(convert_to(jsonb_agg(jsonb_build_array(kind,id,item) ORDER BY kind,id,item)::text,'UTF8')),'hex')
        END
 FROM entries
$$;

-- Lock whole relations on purpose. This is a finite, pessimistic PostgreSQL
-- seam, not a substitute for inventorying side jobs and all privileged DDL.
CREATE FUNCTION de_evidence.drain() RETURNS void
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 -- EXCLUSIVE conflicts with ROW SHARE as well as ROW EXCLUSIVE: an active
 -- SELECT FOR UPDATE on a protected row is not a quiet observation window.
 -- Plain reads (ACCESS SHARE) remain possible. No lock is transferred.
 LOCK TABLE de_evidence.origin,de_guard.seats,de_native.lease,de_native.operation,
   public.companies,public.company_members,public.computers,public.conversation_members,
   public.conversations,public.de_employee_prior_placement,public.de_employee_targeted_pair,
   public.messages,public.participants,public.realtime_outbox,public.sessions,public.users IN EXCLUSIVE MODE NOWAIT;
END $$;

CREATE FUNCTION de_evidence.admission(actor text, recipient text, pairing text, assignment text,
                                       manager_pin text, owner_pin text) RETURNS text
LANGUAGE sql IMMUTABLE SET search_path=pg_catalog AS $$
 SELECT encode(sha256(convert_to(jsonb_build_array(actor,recipient,pairing,assignment,manager_pin,owner_pin)::text,'UTF8')),'hex')
$$;

-- Both selectors derive the same safe projection, without exporting secrets,
-- history, SQL configuration or the original controller ticket.
CREATE FUNCTION de_evidence.project(ws text) RETURNS jsonb
LANGUAGE sql VOLATILE SET search_path=pg_catalog AS $$
 SELECT jsonb_build_object('workspace',g.workspace,'tenant',o.tenant,'employee',g.employee,'computer',g.device,
    'room',g.room,'host',p.host,'instance',p.instance,'manager',l.actor,'owner',l.recipient,
    'request_id',g.request_id,'grant_id',g.grant_id,
    'snapshot_sha256',o.snapshot_sha256,'grant_sha256',o.grant_sha256,'action_sha256',o.action_sha256,
    'lease_id',o.lease_id,'epoch',o.epoch,'realm_sha256',o.realm_sha256,'role_layout_sha256',o.role_layout_sha256,
    'admission_sha256',o.admission_sha256,
    'acquired_at',to_char(g.armed_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
    'committed_at',to_char(k.committed AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
    'expires',floor(extract(epoch FROM l.expires))::bigint)
 FROM de_evidence.origin o JOIN de_guard.seats g USING(workspace) JOIN de_native.lease l USING(workspace)
 JOIN public.de_employee_targeted_pair p ON (p.company_id,p.employee_id,p.computer_id)=(g.workspace,g.employee,g.device)
 CROSS JOIN LATERAL (SELECT pg_xact_commit_timestamp(o.xmin) AS committed) k
 WHERE o.workspace=ws AND k.committed IS NOT NULL AND k.committed>=g.armed_at
   AND o.xmin=g.xmin AND o.xmin=l.xmin AND g.ctid=o.guard_tuple AND l.ctid=o.native_tuple
   AND g.armed_at IS NOT NULL AND p.host IS NOT NULL
   AND o.realm_sha256=de_evidence.realm() AND o.role_layout_sha256=de_evidence.layout()
   AND de_native.check_pins(ws)
   AND NOT EXISTS(SELECT FROM de_native.operation WHERE workspace=ws)
   AND EXISTS (SELECT FROM public.computers d WHERE (d.company_id,d.id)=(ws,g.device)
               AND d.revoked_at IS NULL AND d.credential_hash IS NOT NULL)
   AND EXISTS (SELECT FROM public.conversations c WHERE (c.company_id,c.id,c.kind)=(ws,g.room,'direct'))
   AND (SELECT count(*) FROM public.conversation_members m WHERE (m.company_id,m.conversation_id)=(ws,g.room))=2
   AND (SELECT count(*) FROM public.conversation_members m WHERE (m.company_id,m.conversation_id)=(ws,g.room)
        AND m.participant_id IN(g.employee,g.recipient))=2
   AND o.admission_sha256=de_evidence.admission(l.actor,l.recipient,l.pair_request,l.assignment,l.manager_session,l.owner_session)
$$;

CREATE FUNCTION de_evidence.arm(ws text, tenant_id text, emp text, dev text, dm text, host_id text, inst text,
 rid text, gid text, snap_sha text, grant_sha text, action_sha text, expected_realm text, expected_layout text,
 manager_id text, owner_id text, pairing text, assignment text, manager_pin text, owner_pin text, native_canary text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE r text; layout_hash text; lid text; ep text;
BEGIN
 IF session_user<>'de_native_issuer' OR ws IS NULL OR tenant_id IS NULL OR tenant_id !~ '^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}$'
    OR snap_sha IS NULL OR snap_sha !~ '^[0-9a-f]{64}$' OR grant_sha IS NULL OR grant_sha !~ '^[0-9a-f]{64}$'
    OR action_sha IS NULL OR action_sha !~ '^[0-9a-f]{64}$' THEN
   RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='DE_EVIDENCE_ARM_REFUSED';
 END IF;
 PERFORM de_evidence.drain();
 r:=de_evidence.realm(); layout_hash:=de_evidence.layout();
 IF r IS NULL OR layout_hash IS NULL OR (r,layout_hash) IS DISTINCT FROM (expected_realm,expected_layout)
    OR current_setting('track_commit_timestamp')<>'on' OR current_setting('fsync')<>'on' OR pg_is_in_recovery()
    OR NOT EXISTS(SELECT FROM public.de_employee_targeted_pair WHERE (company_id,employee_id,computer_id,host,instance)
                  =(ws,emp,dev,host_id,inst)) THEN
   RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='DE_EVIDENCE_ARM_REFUSED';
 END IF;
 PERFORM de_native.arm(ws,emp,dev,dm,rid,gid,manager_id,owner_id,inst,pairing,assignment,manager_pin,owner_pin,native_canary);
 lid:=replace(gen_random_uuid()::text,'-',''); ep:=replace(gen_random_uuid()::text,'-','');
 INSERT INTO de_evidence.origin
 SELECT ws,lid,ep,tenant_id,snap_sha,grant_sha,action_sha,r,layout_hash,
        de_evidence.admission(l.actor,l.recipient,l.pair_request,l.assignment,l.manager_session,l.owner_session),g.ctid,l.ctid
 FROM de_guard.seats g JOIN de_native.lease l USING(workspace) WHERE g.workspace=ws;
 RETURN jsonb_build_object('lease_id',lid,'epoch',ep);
END $$;

-- The origin is obtained in a genuinely read-only transaction; no probe or
-- stored caller challenge can update it. The capture role gets no table ACL;
-- the definer only takes bounded locks and selects, and cannot start retirement.
CREATE FUNCTION de_evidence.read_origin(ws text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 IF session_user<>'de_evidence_origin' OR current_setting('transaction_read_only')<>'on'
    OR pg_is_in_recovery() THEN RETURN NULL; END IF;
 RETURN de_evidence.project(ws)||jsonb_build_object('origin_role',session_user,'db_read_at',
          to_char(clock_timestamp() AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'));
END $$;

CREATE FUNCTION de_evidence.capture(ws text, lid text, ep text, challenge text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE facts jsonb;
BEGIN
 IF session_user<>'de_evidence_capture' OR pg_is_in_recovery()
    OR current_setting('transaction_isolation')<>'read committed' THEN RETURN NULL; END IF;
 PERFORM de_evidence.drain();
 facts:=de_evidence.project(ws);
 IF lid IS NULL OR ep IS NULL OR challenge IS NULL OR challenge !~ '^[0-9a-f]{64}$'
    OR (facts->>'lease_id',facts->>'epoch') IS DISTINCT FROM (lid,ep) THEN
   RETURN NULL;
 END IF;
 RETURN facts||jsonb_build_object('capture_role',session_user,'challenge_sha256',
          encode(sha256(convert_to(challenge,'UTF8')),'hex'),'observed_at',
          to_char(clock_timestamp() AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'));
END $$;

REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA de_evidence FROM PUBLIC;
REVOKE EXECUTE ON FUNCTION de_native.arm(text,text,text,text,text,text,text,text,text,text,text,text,text,text) FROM de_native_issuer;
GRANT USAGE ON SCHEMA de_evidence TO de_native_issuer,de_evidence_origin,de_evidence_capture;
GRANT EXECUTE ON FUNCTION de_evidence.arm(text,text,text,text,text,text,text,text,text,text,text,text,text,text,text,text,text,text,text,text,text) TO de_native_issuer;
GRANT EXECUTE ON FUNCTION de_evidence.read_origin(text) TO de_evidence_origin;
GRANT EXECUTE ON FUNCTION de_evidence.capture(text,text,text,text) TO de_evidence_capture;
ALTER ROLE de_evidence_origin SET default_transaction_read_only=on;
COMMIT;
