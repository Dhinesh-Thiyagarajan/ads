-- Row-level security: a second wall between clients behind the per-request checks in the code.
-- Requests for one business switch to the postroom_tenant role (core.tenant), which only sees rows whose
-- business_id matches postroom.business_id for that transaction. Workers and admin tools keep the normal role.
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'postroom_tenant') THEN
    CREATE ROLE postroom_tenant NOLOGIN;
  END IF;
  IF NOT pg_has_role(current_user, 'postroom_tenant', 'MEMBER') THEN
    EXECUTE format('GRANT postroom_tenant TO %I', current_user);
  END IF;
EXCEPTION WHEN insufficient_privilege THEN
  RAISE WARNING 'Could not create or grant postroom_tenant; row-level security will not be used.';
END $$;

DO $$
DECLARE
  name text;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'postroom_tenant') THEN
    RETURN;
  END IF;
  EXECUTE format('GRANT USAGE ON SCHEMA %I TO postroom_tenant', current_schema());
  EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA %I TO postroom_tenant', current_schema());
  EXECUTE format('GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA %I TO postroom_tenant', current_schema());
  EXECUTE format('ALTER DEFAULT PRIVILEGES IN SCHEMA %I GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO postroom_tenant', current_schema());
  EXECUTE format('ALTER DEFAULT PRIVILEGES IN SCHEMA %I GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO postroom_tenant', current_schema());
  -- Every client-data table. members stays open: it is how a request finds which businesses a user belongs to.
  FOREACH name IN ARRAY ARRAY['accounts','ad_accounts','ad_campaigns','ai_configs','approvals','audit','comments',
      'generation_jobs','growth_state','ideas','media','metrics','notifications','oauth_choices','oauth_states','outbox',
      'posts','profiles','prompt_versions','publication_jobs','publication_logs','review_links','topics'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', name);
    EXECUTE format('CREATE POLICY tenant_only ON %I TO postroom_tenant
                    USING (business_id = current_setting(''postroom.business_id'', true)::bigint)
                    WITH CHECK (business_id = current_setting(''postroom.business_id'', true)::bigint)', name);
  END LOOP;
END $$;
