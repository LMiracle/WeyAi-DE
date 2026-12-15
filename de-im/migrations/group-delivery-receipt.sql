-- Opt-in downstream pilot only. Install after the pinned native message schema.
BEGIN;
CREATE TABLE de_group_delivery_receipt (
  delivery uuid PRIMARY KEY,
  company_id text NOT NULL, employee_id text NOT NULL, conversation_id text NOT NULL,
  root_id text NOT NULL, reply_id text NOT NULL UNIQUE REFERENCES messages(id) ON DELETE CASCADE,
  reply_sequence integer NOT NULL CHECK(reply_sequence>0),
  text_sha256 text NOT NULL CHECK(text_sha256 ~ '^[0-9a-f]{64}$')
);
COMMIT;
