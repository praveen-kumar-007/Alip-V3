-- ALIP v3 platform layer: users, sessions, case membership, tamper-evident audit log, job queue.
-- Not part of the tested core (Appendix C). Added for prompts Step 4 (queue), Step 13 (login) and Step 23 (security, audit).
SET search_path = alip, public;

-- ---------- Users and roles ----------
CREATE TABLE app_user (
  id serial PRIMARY KEY,
  username text NOT NULL UNIQUE CHECK (username ~ '^[a-z0-9_.-]{3,40}$'),
  full_name text NOT NULL,
  role text NOT NULL CHECK (role IN ('reader','reviewer','administrator')),
  password_hash text NOT NULL,                       -- argon2id; never the password
  is_active boolean NOT NULL DEFAULT true,
  must_change_password boolean NOT NULL DEFAULT false,
  failed_logins int NOT NULL DEFAULT 0,
  locked_until timestamptz,
  password_changed_at timestamptz NOT NULL DEFAULT now(),
  created_at timestamptz NOT NULL DEFAULT now(),
  created_by text
);

-- Server-side sessions. Only the SHA-256 of the token is stored, so a database leak does not leak sessions.
CREATE TABLE app_session (
  id bigserial PRIMARY KEY,
  token_sha256 text NOT NULL UNIQUE,
  user_id int NOT NULL REFERENCES app_user,
  csrf_token text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  last_seen_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL,
  revoked_at timestamptz,
  ip text, user_agent text
);
CREATE INDEX ON app_session (user_id);

-- Which user may open which case. Administrators see every case; everyone else only their cases.
CREATE TABLE case_member (
  case_id int NOT NULL REFERENCES court_case,
  user_id int NOT NULL REFERENCES app_user,
  added_by text NOT NULL, added_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (case_id, user_id)
);

-- ---------- Audit log: append-only and hash-chained ----------
CREATE TABLE audit_log (
  id bigserial PRIMARY KEY,
  at timestamptz NOT NULL DEFAULT clock_timestamp(),
  actor text NOT NULL,                 -- username, or 'system:<stage>'
  actor_role text,
  action text NOT NULL,                -- e.g. span.confirm, tally.reject, auth.login_failed
  entity text NOT NULL,
  entity_id text,
  case_id int,
  before jsonb, after jsonb,
  ip text, request_id text,
  prev_hash text,
  row_hash text NOT NULL
);
CREATE INDEX ON audit_log (case_id, at);
CREATE INDEX ON audit_log (entity, entity_id);

CREATE FUNCTION audit_log_chain() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE last_hash text;
BEGIN
  PERFORM pg_advisory_xact_lock(727274001);          -- one writer at a time keeps the chain linear
  SELECT row_hash INTO last_hash FROM alip.audit_log ORDER BY id DESC LIMIT 1;
  NEW.at := clock_timestamp();
  NEW.prev_hash := last_hash;
  NEW.row_hash := encode(sha256(convert_to(
      coalesce(last_hash,'') || '|' || NEW.at::text || '|' || NEW.actor || '|' || NEW.action || '|' ||
      NEW.entity || '|' || coalesce(NEW.entity_id,'') || '|' || coalesce(NEW.case_id::text,'') || '|' ||
      coalesce(NEW.before::text,'') || '|' || coalesce(NEW.after::text,''), 'UTF8')), 'hex');
  RETURN NEW;
END $$;
CREATE TRIGGER audit_log_chain_trg BEFORE INSERT ON audit_log FOR EACH ROW EXECUTE FUNCTION audit_log_chain();

CREATE FUNCTION audit_log_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'audit_log is append-only: % is not allowed', TG_OP USING ERRCODE = 'restrict_violation';
END $$;
CREATE TRIGGER audit_log_no_change BEFORE UPDATE OR DELETE ON audit_log FOR EACH ROW EXECUTE FUNCTION audit_log_immutable();
CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON audit_log FOR EACH STATEMENT EXECUTE FUNCTION audit_log_immutable();

-- Returns the ids of rows whose stored hash does not equal the recomputed hash. Zero rows = chain intact.
CREATE VIEW check_audit_chain_broken AS
SELECT a.id FROM audit_log a
LEFT JOIN LATERAL (SELECT row_hash FROM audit_log p WHERE p.id < a.id ORDER BY p.id DESC LIMIT 1) prev ON true
WHERE a.prev_hash IS DISTINCT FROM prev.row_hash
   OR a.row_hash <> encode(sha256(convert_to(
      coalesce(prev.row_hash,'') || '|' || a.at::text || '|' || a.actor || '|' || a.action || '|' ||
      a.entity || '|' || coalesce(a.entity_id,'') || '|' || coalesce(a.case_id::text,'') || '|' ||
      coalesce(a.before::text,'') || '|' || coalesce(a.after::text,''), 'UTF8')), 'hex');

-- ---------- Job queue (PostgreSQL, FOR UPDATE SKIP LOCKED; same pattern as ALIP v2 ops.ingest_job) ----------
CREATE TABLE job (
  id bigserial PRIMARY KEY,
  kind text NOT NULL CHECK (kind IN ('pipeline','retally','reindex','export')),
  case_id int NOT NULL REFERENCES court_case,
  book_id int REFERENCES book,
  payload jsonb NOT NULL DEFAULT '{}',
  status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','waiting_review','done','failed','cancelled')),
  stage text,
  attempts int NOT NULL DEFAULT 0,
  max_attempts int NOT NULL DEFAULT 3,
  locked_by text, locked_at timestamptz, heartbeat_at timestamptz,
  not_before timestamptz NOT NULL DEFAULT now(),
  last_error text,
  progress jsonb NOT NULL DEFAULT '{}',
  created_by text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz
);
CREATE INDEX ON job (status, not_before);
CREATE INDEX ON job (book_id);

CREATE TABLE job_event (
  id bigserial PRIMARY KEY,
  job_id bigint NOT NULL REFERENCES job,
  at timestamptz NOT NULL DEFAULT clock_timestamp(),
  stage text NOT NULL,
  level text NOT NULL CHECK (level IN ('started','ok','warn','gate_blocked','failed')),
  message text NOT NULL,
  stats jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX ON job_event (job_id, at);
