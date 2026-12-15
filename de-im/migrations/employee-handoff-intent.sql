-- Optional, installed only on the explicitly approved pilot IM. No default trusted signing key.
BEGIN;
CREATE TABLE de_handoff_trust(workspace text PRIMARY KEY REFERENCES companies(id), tenant text NOT NULL UNIQUE, lease_public text NOT NULL CHECK(lease_public ~ '^[0-9a-f]{64}$'));
CREATE TABLE de_handoff_receipt(id uuid PRIMARY KEY,workspace text NOT NULL,employee text NOT NULL,digest text NOT NULL,source text NOT NULL,old_assignment text NOT NULL,destination text NOT NULL,new_assignment text NOT NULL,generation bigint NOT NULL, UNIQUE(workspace,employee,generation));
COMMIT;
