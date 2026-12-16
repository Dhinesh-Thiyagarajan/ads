-- Importing a client's existing posts and their results, so learning starts from real history.
ALTER TABLE posts ADD COLUMN origin text NOT NULL DEFAULT 'app' CHECK (origin IN ('app','imported'));
CREATE INDEX posts_external ON posts(business_id,platform,external_id) WHERE external_id IS NOT NULL;

ALTER TABLE accounts ADD COLUMN import_requested_at timestamptz;
ALTER TABLE accounts ADD COLUMN import_months int NOT NULL DEFAULT 6 CHECK (import_months BETWEEN 1 AND 12);
ALTER TABLE accounts ADD COLUMN imported_at timestamptz;
ALTER TABLE accounts ADD COLUMN import_result jsonb NOT NULL DEFAULT '{}';
