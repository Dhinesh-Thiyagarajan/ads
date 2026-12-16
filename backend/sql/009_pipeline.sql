-- Two-phase generation: every client's text is written first (one text model load), then every image is
-- drawn (one image model load). A job waits in 'drawing' while its posts wait for their pictures.
ALTER TABLE generation_jobs DROP CONSTRAINT generation_jobs_state_check;
ALTER TABLE generation_jobs ADD CONSTRAINT generation_jobs_state_check
  CHECK (state IN ('queued','running','drawing','done','failed','cancelled'));
DROP INDEX active_plan;
CREATE UNIQUE INDEX active_plan ON generation_jobs(business_id) WHERE mode='plan' AND state IN ('queued','running','drawing');
DROP INDEX active_regenerate;
CREATE UNIQUE INDEX active_regenerate ON generation_jobs(post_id)
  WHERE mode IN ('caption','image','carousel') AND state IN ('queued','running','drawing');

-- The job that is drawing a post's picture; posts waiting for one carry creative.needs_art.
ALTER TABLE posts ADD COLUMN job_id bigint;
CREATE INDEX posts_needing_art ON posts(job_id) WHERE status='generating';

-- Whether this server started the GPU pod, and when it last had work, so it can stop it when idle.
CREATE TABLE gpu_state (
  id int PRIMARY KEY CHECK (id = 1), status text NOT NULL DEFAULT 'stopped', ours boolean NOT NULL DEFAULT false,
  started_at timestamptz, stopped_at timestamptz, last_work_at timestamptz
);
