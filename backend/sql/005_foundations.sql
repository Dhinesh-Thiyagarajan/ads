-- Engineering foundations: fair job queues, two-factor sign-in, token expiry warnings.

-- How many times a generation job was started; a job that keeps crashing the worker is failed after a few tries.
ALTER TABLE generation_jobs ADD COLUMN attempts int NOT NULL DEFAULT 0;
-- Plans now save each draft as soon as it is ready.
ALTER TABLE generation_jobs ADD COLUMN done_count int NOT NULL DEFAULT 0;
CREATE INDEX generation_queue ON generation_jobs (state, ready_at) WHERE state IN ('queued','running');

-- Time-based one-time codes (RFC 6238). The secret is encrypted like platform tokens.
ALTER TABLE users ADD COLUMN totp_secret text;
ALTER TABLE users ADD COLUMN totp_enabled boolean NOT NULL DEFAULT false;
ALTER TABLE users ADD COLUMN totp_last_step bigint NOT NULL DEFAULT 0;

-- When the owner was last warned that an account's access is about to run out.
ALTER TABLE accounts ADD COLUMN expiry_warned_at timestamptz;

CREATE INDEX posts_schedule ON posts (business_id, scheduled_at) WHERE deleted_at IS NULL;
CREATE INDEX posts_status ON posts (business_id, status) WHERE deleted_at IS NULL;

-- Reject with a reason, and regenerate with instructions. Both feed refinement.
ALTER TABLE approvals ADD COLUMN reason text NOT NULL DEFAULT '';
ALTER TABLE approvals ADD COLUMN channel text NOT NULL DEFAULT 'app' CHECK (channel IN ('app','link'));
ALTER TABLE generation_jobs ADD COLUMN instructions text NOT NULL DEFAULT '';
ALTER TABLE generation_jobs DROP CONSTRAINT generation_jobs_mode_check;
ALTER TABLE generation_jobs ADD CONSTRAINT generation_jobs_mode_check CHECK (mode IN ('plan','caption','image','carousel'));

-- Google Business Profile as a fourth platform.
ALTER TABLE accounts DROP CONSTRAINT accounts_platform_check;
ALTER TABLE accounts ADD CONSTRAINT accounts_platform_check CHECK (platform IN ('instagram','linkedin','facebook','google_business'));
ALTER TABLE posts DROP CONSTRAINT posts_platform_check;
ALTER TABLE posts ADD CONSTRAINT posts_platform_check CHECK (platform IN ('instagram','linkedin','facebook','google_business'));

-- Direct messages (Instagram and Messenger) share the comment inbox: same sorting, approval and sending.
ALTER TABLE comments ADD COLUMN kind text NOT NULL DEFAULT 'comment' CHECK (kind IN ('comment','message'));
ALTER TABLE comments ADD COLUMN account_id bigint;
ALTER TABLE comments ADD COLUMN thread_id text;
ALTER TABLE comments ALTER COLUMN post_id DROP NOT NULL;
ALTER TABLE comments ADD CONSTRAINT comments_post_or_account CHECK (post_id IS NOT NULL OR account_id IS NOT NULL);
ALTER TABLE growth_state ADD COLUMN messages_synced_at timestamptz;
ALTER TABLE growth_state ADD COLUMN sync_requested_at timestamptz;

-- Media library: the client's own photos, usable as post images or as poster artwork.
ALTER TABLE media DROP CONSTRAINT media_kind_check;
ALTER TABLE media ADD CONSTRAINT media_kind_check CHECK (kind IN ('logo','reference','creative','library'));
ALTER TABLE media ADD COLUMN label text NOT NULL DEFAULT '';
ALTER TABLE media ADD COLUMN archived boolean NOT NULL DEFAULT false;
ALTER TABLE media ADD COLUMN used_count int NOT NULL DEFAULT 0;
CREATE INDEX media_library ON media (business_id, kind, created_at DESC) WHERE NOT archived;
-- Brand kit: fonts, poster style and how artwork is chosen.
ALTER TABLE profiles ADD COLUMN brand_kit jsonb NOT NULL DEFAULT '{}';

-- WhatsApp: the owner's number, approval links and an outbox the publication worker sends from.
ALTER TABLE businesses ADD COLUMN whatsapp text NOT NULL DEFAULT '';
ALTER TABLE businesses ADD COLUMN whatsapp_alerts boolean NOT NULL DEFAULT false;
CREATE TABLE review_links (
  token_hash text PRIMARY KEY, business_id bigint NOT NULL REFERENCES businesses ON DELETE CASCADE,
  user_id bigint NOT NULL REFERENCES users ON DELETE CASCADE, post_ids bigint[] NOT NULL,
  expires_at timestamptz NOT NULL, opened_at timestamptz, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE outbox (
  id bigserial PRIMARY KEY, business_id bigint NOT NULL REFERENCES businesses ON DELETE CASCADE,
  channel text NOT NULL CHECK (channel IN ('whatsapp')), recipient text NOT NULL,
  body text NOT NULL, template jsonb NOT NULL DEFAULT '{}',
  state text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued','sending','sent','sandbox','failed')),
  attempts int NOT NULL DEFAULT 0, run_at timestamptz NOT NULL DEFAULT now(), error text,
  external_id text, created_at timestamptz NOT NULL DEFAULT now(), sent_at timestamptz
);
CREATE INDEX outbox_due ON outbox (run_at) WHERE state='queued';

-- Monthly reports: one notification per month per client.
ALTER TABLE growth_state ADD COLUMN report_month text;
