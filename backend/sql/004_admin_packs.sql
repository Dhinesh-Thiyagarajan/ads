-- Managed service: platform admins, client packs, invite and reset links, refinement by post count.
ALTER TABLE users ADD COLUMN is_admin boolean NOT NULL DEFAULT false;
-- When the user first set a password. Invited users have none until they open their link.
ALTER TABLE users ADD COLUMN activated_at timestamptz DEFAULT now();

ALTER TABLE businesses
  ADD COLUMN pack text NOT NULL DEFAULT 'max' CHECK (pack IN ('basic','max')),
  ADD COLUMN status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','suspended')),
  ADD COLUMN hidden_sections text[] NOT NULL DEFAULT '{}';

-- One-time links for setting a first password (invite) or a new one (reset). Only the hash is stored.
CREATE TABLE access_links (
  token_hash text PRIMARY KEY,
  user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE,
  purpose text NOT NULL CHECK (purpose IN ('invite','reset')),
  created_by bigint REFERENCES users ON DELETE SET NULL,
  expires_at timestamptz NOT NULL,
  used_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX access_links_user ON access_links (user_id);

-- How many mature posts the last refinement looked at, so the next one runs after N more.
ALTER TABLE growth_state ADD COLUMN learned_posts int NOT NULL DEFAULT 0;
