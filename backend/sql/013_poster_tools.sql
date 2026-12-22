-- The poster editor's saved templates, and the posters a post had before (to go back to one).
CREATE TABLE poster_templates (
  id bigserial PRIMARY KEY, business_id bigint NOT NULL REFERENCES businesses ON DELETE CASCADE,
  name text NOT NULL, direction text NOT NULL, logo_id bigint, design jsonb NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now(), UNIQUE (business_id,name)
);
CREATE TABLE poster_versions (
  id bigserial PRIMARY KEY, business_id bigint NOT NULL, post_id bigint NOT NULL,
  media_ids bigint[] NOT NULL, creative jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (post_id,media_ids), FOREIGN KEY (business_id,post_id) REFERENCES posts(business_id,id) ON DELETE CASCADE
);

DO $$
DECLARE
  name text;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'postroom_tenant') THEN
    RETURN;
  END IF;
  FOREACH name IN ARRAY ARRAY['poster_templates','poster_versions'] LOOP
    EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO postroom_tenant', name);
    EXECUTE format('GRANT USAGE, SELECT, UPDATE ON SEQUENCE %I TO postroom_tenant', name || '_id_seq');
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', name);
    EXECUTE format('CREATE POLICY tenant_only ON %I TO postroom_tenant
                    USING (business_id = current_setting(''postroom.business_id'', true)::bigint)
                    WITH CHECK (business_id = current_setting(''postroom.business_id'', true)::bigint)', name);
  END LOOP;
END $$;
