-- Image themes: the art style of poster artwork (anime, cartoon, realistic, infographic…).
-- Built-in themes live in backend/themes.py. A row here adds a theme, or rewrites a built-in one with the same key.
-- Themes are shared by every client, so this table has no business_id and no row-level security.
CREATE TABLE image_themes (
  key text PRIMARY KEY CHECK (key ~ '^[a-z0-9_-]{2,40}$'),
  label text NOT NULL, description text NOT NULL DEFAULT '',
  prompt text NOT NULL, negative text NOT NULL DEFAULT '', writer_hint text NOT NULL DEFAULT '',
  archived boolean NOT NULL DEFAULT false, created_by bigint REFERENCES users ON DELETE SET NULL,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);

-- The theme chosen for a content plan or an image regeneration. NULL: the brand kit's default theme.
ALTER TABLE generation_jobs ADD COLUMN theme text;

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'postroom_tenant') THEN
    GRANT SELECT ON image_themes TO postroom_tenant;
  END IF;
END $$;
