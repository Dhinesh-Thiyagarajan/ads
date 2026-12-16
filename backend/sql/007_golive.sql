-- The Facebook user who connected a Page or Instagram account, so Meta's deauthorize and
-- data-deletion callbacks can find the connections that belong to them.
ALTER TABLE accounts ADD COLUMN meta_user_id text NOT NULL DEFAULT '';
CREATE INDEX accounts_meta_user ON accounts(meta_user_id) WHERE meta_user_id<>'';

CREATE TABLE data_deletions (
  code text PRIMARY KEY, meta_user_id text NOT NULL, kind text NOT NULL CHECK (kind IN ('deletion','deauthorize')),
  accounts int NOT NULL DEFAULT 0, created_at timestamptz NOT NULL DEFAULT now(), completed_at timestamptz
);

-- Each worker records when it last ran, for the status check uptime monitors call.
CREATE TABLE worker_heartbeats (name text PRIMARY KEY, beat_at timestamptz NOT NULL DEFAULT now());
