-- Auto ad budget: boosted posts on Meta share one campaign per client and month (a "pool") whose
-- lifetime budget is the rest of the month's allowance. Meta never spends past it, spreads it over the
-- remaining days and moves it between the ads by reach. A daily rebalance keeps the allowance in step
-- with the monthly cap and pauses ads that reach clearly fewer people per rupee after a fair test.
-- Google ads keep fixed budgets.

CREATE TABLE ad_pools (
  id bigserial PRIMARY KEY,
  business_id bigint NOT NULL REFERENCES businesses ON DELETE CASCADE,
  ad_account_id bigint NOT NULL,
  month date NOT NULL,
  status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','active','paused','closed')),
  -- Lifetime budget set on the platform campaign: spend so far plus what may still be spent this month.
  budget numeric(12,2) NOT NULL DEFAULT 0 CHECK (budget >= 0),
  spend numeric(12,2) NOT NULL DEFAULT 0,
  currency text NOT NULL,
  external jsonb NOT NULL DEFAULT '{}',
  synced_at timestamptz, rebalanced_at timestamptz, error text,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (business_id,id),
  UNIQUE (business_id,ad_account_id,month),
  FOREIGN KEY (business_id,ad_account_id) REFERENCES ad_accounts(business_id,id)
);

-- Every automatic change, with the reason shown to the owner.
CREATE TABLE ad_budget_changes (
  id bigserial PRIMARY KEY,
  business_id bigint NOT NULL REFERENCES businesses ON DELETE CASCADE,
  pool_id bigint, campaign_id bigint,
  kind text NOT NULL CHECK (kind IN ('budget','paused','suggested','closed')),
  old_value numeric(12,2), new_value numeric(12,2),
  reason text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ad_budget_changes_business ON ad_budget_changes(business_id,created_at DESC);

-- Ads in a pool have no budget of their own: the pool's budget is shared.
ALTER TABLE ad_campaigns
  ADD COLUMN auto boolean NOT NULL DEFAULT false,
  ADD COLUMN pool_id bigint,
  ADD COLUMN source text NOT NULL DEFAULT 'owner' CHECK (source IN ('owner','suggested')),
  ADD COLUMN note text,
  ADD FOREIGN KEY (business_id,pool_id) REFERENCES ad_pools(business_id,id);
ALTER TABLE ad_campaigns DROP CONSTRAINT ad_campaigns_objective_check;
ALTER TABLE ad_campaigns ADD CONSTRAINT ad_campaigns_objective_check
  CHECK (objective IN ('traffic','engagement','search','reach'));
ALTER TABLE ad_campaigns DROP CONSTRAINT ad_campaigns_daily_budget_check;
ALTER TABLE ad_campaigns ADD CONSTRAINT ad_campaigns_daily_budget_check CHECK (auto OR daily_budget > 0);
ALTER TABLE ad_campaigns ADD CONSTRAINT ad_campaigns_auto_meta CHECK (NOT auto OR provider = 'meta_ads');

ALTER TABLE growth_state ADD COLUMN suggested_at timestamptz;

DO $$
DECLARE
  name text;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'postroom_tenant') THEN
    RETURN;
  END IF;
  FOREACH name IN ARRAY ARRAY['ad_pools','ad_budget_changes'] LOOP
    EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO postroom_tenant', name);
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', name);
    EXECUTE format('CREATE POLICY tenant_only ON %I TO postroom_tenant
                    USING (business_id = current_setting(''postroom.business_id'', true)::bigint)
                    WITH CHECK (business_id = current_setting(''postroom.business_id'', true)::bigint)', name);
  END LOOP;
END $$;
