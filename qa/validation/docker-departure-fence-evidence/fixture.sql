-- Minimal native-shaped tables for the separate evidence experiment only.
REVOKE ALL ON DATABASE fence_evidence_fixture FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
CREATE TABLE companies(id text PRIMARY KEY, owner_user_id text NOT NULL);
CREATE TABLE users(id text PRIMARY KEY, suspended_at timestamptz, deleted_at timestamptz, is_admin boolean NOT NULL DEFAULT false);
CREATE TABLE company_members(company_id text NOT NULL, user_id text NOT NULL, role text NOT NULL, PRIMARY KEY(company_id,user_id));
CREATE TABLE sessions(token_hash text PRIMARY KEY, user_id text NOT NULL, expires_at timestamptz NOT NULL, last_used_at timestamptz NOT NULL);
CREATE TABLE computers(company_id text NOT NULL, id text NOT NULL, kind text NOT NULL, owner_user_id text NOT NULL,
                        revoked_at timestamptz, credential_hash text, status text NOT NULL, PRIMARY KEY(company_id,id));
CREATE TABLE participants(company_id text NOT NULL, id text NOT NULL, kind text NOT NULL, computer_id text,
                           departed_at timestamptz, status text, status_updated_at timestamptz,
                           PRIMARY KEY(company_id,id));
CREATE TABLE conversations(company_id text NOT NULL, id text NOT NULL, kind text NOT NULL, PRIMARY KEY(company_id,id));
CREATE TABLE conversation_members(company_id text NOT NULL, conversation_id text NOT NULL, participant_id text NOT NULL,
                                  PRIMARY KEY(company_id,conversation_id,participant_id));
CREATE TABLE messages(company_id text NOT NULL, conversation_id text NOT NULL, id text PRIMARY KEY, body text NOT NULL);
CREATE TABLE realtime_outbox(id text PRIMARY KEY, channel text NOT NULL, payload jsonb NOT NULL);

INSERT INTO companies VALUES ('scope','manager-a');
INSERT INTO users(id) VALUES ('manager-a'),('member-a');
INSERT INTO company_members VALUES ('scope','manager-a','owner'),('scope','member-a','member');
INSERT INTO computers VALUES ('scope','device-a','local','member-a',NULL,'fixture-device-canary','online');
INSERT INTO participants(company_id,id,kind,computer_id) VALUES
 ('scope','employee-a','agent','device-a'),
 ('scope','manager-a','human',NULL),('scope','member-a','human',NULL);
INSERT INTO conversations VALUES ('scope','direct-a','direct'),('scope','other-room','direct');
INSERT INTO conversation_members VALUES ('scope','direct-a','employee-a'),('scope','direct-a','member-a');
INSERT INTO messages VALUES ('scope','direct-a','original','isolated secret DM text'),
                            ('scope','other-room','sibling','fixture sibling');
