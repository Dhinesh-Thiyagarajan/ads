-- Meta analytics: a daily snapshot of each connected Facebook Page and Instagram account (followers, reach,
-- views, profile visits), its audience (age, gender, city, country) and when its followers are online.
-- Meta keeps account-level data for about 90 days and keeps renaming metrics; the snapshots keep history.

CREATE TABLE account_stats (
  id bigserial PRIMARY KEY,
  business_id bigint NOT NULL REFERENCES businesses ON DELETE CASCADE,
  account_id bigint NOT NULL,
  day date NOT NULL,
  -- Numbers for that day, e.g. {"followers": 1200, "reach": 340, "views": 900, "profile_views": 25}.
  stats jsonb NOT NULL DEFAULT '{}',
  -- Shares by dimension, e.g. {"age": {"25-34": 410}, "gender": {"F": 600}, "city": {...}, "country": {...}}.
  audience jsonb NOT NULL DEFAULT '{}',
  -- Followers online by UTC hour, {"0": 12, ..., "23": 40}.
  online jsonb NOT NULL DEFAULT '{}',
  collected_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (account_id,day),
  FOREIGN KEY (business_id,account_id) REFERENCES accounts(business_id,id) ON DELETE CASCADE
);
CREATE INDEX account_stats_business ON account_stats(business_id,day);

ALTER TABLE growth_state ADD COLUMN stats_synced_at timestamptz;

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'postroom_tenant') THEN
    RETURN;
  END IF;
  GRANT SELECT, INSERT, UPDATE, DELETE ON account_stats TO postroom_tenant;
  ALTER TABLE account_stats ENABLE ROW LEVEL SECURITY;
  CREATE POLICY tenant_only ON account_stats TO postroom_tenant
    USING (business_id = current_setting('postroom.business_id', true)::bigint)
    WITH CHECK (business_id = current_setting('postroom.business_id', true)::bigint);
END $$;
