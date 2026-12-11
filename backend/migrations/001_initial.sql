CREATE TABLE IF NOT EXISTS teams (
  id text PRIMARY KEY, name text NOT NULL, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS members (
  team_id text NOT NULL REFERENCES teams(id), subject text NOT NULL, email text NOT NULL,
  role text NOT NULL CHECK (role IN ('owner','tester','viewer')), PRIMARY KEY (team_id, subject)
);
CREATE TABLE IF NOT EXISTS records (
  team_id text NOT NULL REFERENCES teams(id), kind text NOT NULL, id text NOT NULL,
  status text, site_url text, data jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY(team_id, kind, id)
);
CREATE INDEX IF NOT EXISTS records_by_kind ON records(team_id, kind, created_at DESC);
CREATE INDEX IF NOT EXISTS records_by_status ON records(team_id, kind, status);
CREATE TABLE IF NOT EXISTS agent_snapshots (
  team_id text NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
  session_id text NOT NULL, snapshot_id text NOT NULL, data jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY(team_id,session_id,snapshot_id)
);
CREATE TABLE IF NOT EXISTS test_revisions (
  team_id text NOT NULL REFERENCES teams(id), test_id text NOT NULL, revision integer NOT NULL,
  data jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY(team_id, test_id, revision)
);
CREATE TABLE IF NOT EXISTS ai_usage (
  id uuid PRIMARY KEY, team_id text NOT NULL REFERENCES teams(id), task text NOT NULL,
  model text NOT NULL, scan_id text, reserved_tokens integer NOT NULL DEFAULT 0,
  input_tokens integer NOT NULL DEFAULT 0, output_tokens integer NOT NULL DEFAULT 0,
  audio_seconds numeric NOT NULL DEFAULT 0, status text NOT NULL DEFAULT 'reserved',
  error text, created_at timestamptz NOT NULL DEFAULT now(), finished_at timestamptz
);
CREATE INDEX IF NOT EXISTS ai_usage_budget ON ai_usage(team_id, created_at);
CREATE TABLE IF NOT EXISTS ai_cache (
  team_id text NOT NULL REFERENCES teams(id), key text NOT NULL, data jsonb NOT NULL,
  expires_at timestamptz NOT NULL, PRIMARY KEY(team_id,key)
);
