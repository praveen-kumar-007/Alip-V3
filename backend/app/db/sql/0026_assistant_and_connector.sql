-- 0026 Ask ALIP and the /mcp connector (6 December 2026, docs/DECISIONS.md D-38).
--
-- The user's instruction: "add the feature of ALIP v2 - the Ask ALIP page - to v3, working as usual but on v3's data
-- only; and add the MCP for v3 as /mcp so that I can connect Claude to it and ask questions there".
--
-- Both only READ the record of v3, through the same read-only tools (app/connector/tools.py). Nothing here can change
-- a case. A conversation belongs to one user and is pinned to at most one case the user may open.
--
--   assistant_conversation / assistant_message   the Ask ALIP page's conversations and their turns
--   assistant_run_event                          what a running answer has done so far (pages read, text written),
--                                                kept so that a page that comes back can replay it
--   assistant_pref                               the user's chosen depth of answers
--   oauth_client / oauth_code / oauth_token      sign-in of an assistant (Claude, ChatGPT ...) to /mcp: OAuth 2.1
--                                                with PKCE. Only SHA-256 hashes of codes and tokens are stored.

CREATE TABLE assistant_conversation (
  id serial PRIMARY KEY,
  user_id int NOT NULL REFERENCES app_user,
  case_id int REFERENCES court_case ON DELETE SET NULL,
  title text NOT NULL DEFAULT 'New conversation',
  archived boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON assistant_conversation (user_id, archived, updated_at DESC);

CREATE TABLE assistant_message (
  id serial PRIMARY KEY,
  conversation_id int NOT NULL REFERENCES assistant_conversation ON DELETE CASCADE,
  role text NOT NULL CHECK (role IN ('user', 'assistant')),
  content text NOT NULL DEFAULT '',
  status text NOT NULL DEFAULT 'ok' CHECK (status IN ('ok', 'running', 'stopped', 'error', 'blocked')),
  depth text,
  model text,
  tools jsonb,
  citations jsonb,
  usage jsonb,
  cost_usd numeric(10, 4),
  latency_ms int,
  heartbeat_at timestamptz,
  stop_requested boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON assistant_message (conversation_id, id);

CREATE TABLE assistant_run_event (
  message_id int NOT NULL REFERENCES assistant_message ON DELETE CASCADE,
  seq int NOT NULL,
  kind text NOT NULL,
  body jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (message_id, seq)
);

CREATE TABLE assistant_pref (
  user_id int PRIMARY KEY REFERENCES app_user,
  depth text NOT NULL DEFAULT 'no_limit' CHECK (depth IN ('no_limit', 'high', 'moderate', 'low')),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE oauth_client (
  client_id text PRIMARY KEY,
  client_name text NOT NULL,
  redirect_uris jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE oauth_code (
  code_sha text PRIMARY KEY,
  client_id text NOT NULL REFERENCES oauth_client ON DELETE CASCADE,
  user_id int NOT NULL REFERENCES app_user,
  redirect_uri text NOT NULL,
  code_challenge text NOT NULL,
  expires_at timestamptz NOT NULL
);

CREATE TABLE oauth_token (
  token_sha text PRIMARY KEY,
  kind text NOT NULL CHECK (kind IN ('access', 'refresh')),
  client_id text NOT NULL REFERENCES oauth_client ON DELETE CASCADE,
  user_id int NOT NULL REFERENCES app_user,
  expires_at timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON oauth_token (user_id);
