-- Runs as the owner role. The application connects as desk_app, which is neither owner nor superuser.
CREATE FUNCTION desk_tenant() RETURNS uuid LANGUAGE sql STABLE AS
$$ SELECT nullif(current_setting('app.tenant_id', true), '')::uuid $$;

------------------------------------------------------------------ tenants and people
CREATE TABLE tenants (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  slug text NOT NULL UNIQUE,
  name text NOT NULL,
  kind text NOT NULL DEFAULT 'manufacturer' CHECK (kind IN ('manufacturer','platform')),
  timezone text NOT NULL DEFAULT 'Europe/Berlin',
  legal_name text, address text, contact_email text,
  main_establishment char(2),
  establishment_basis text,
  ai_enabled boolean NOT NULL DEFAULT true,
  daily_cost_cap numeric(10,4) NOT NULL DEFAULT 25,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE users (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL DEFAULT desk_tenant() REFERENCES tenants(id),
  email text NOT NULL,
  name text NOT NULL,
  role text NOT NULL CHECK (role IN ('analyst','approver','tenant_admin','auditor','operator')),
  duties text[] NOT NULL DEFAULT '{}',   -- representative, backup_analyst, backup_approver, manager
  password_hash text NOT NULL,
  disabled boolean NOT NULL DEFAULT false,
  failed_logins int NOT NULL DEFAULT 0,
  locked_until timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, email), UNIQUE (tenant_id, id)
);

CREATE TABLE sessions (
  id text PRIMARY KEY,                   -- sha256 of the random token, never the token
  tenant_id uuid NOT NULL DEFAULT desk_tenant() REFERENCES tenants(id),
  user_id uuid NOT NULL,
  created_at timestamptz NOT NULL,
  last_seen_at timestamptz NOT NULL,
  expires_at timestamptz NOT NULL,
  support_tenant uuid, support_grant uuid,
  FOREIGN KEY (tenant_id, user_id) REFERENCES users(tenant_id, id)
);

CREATE TABLE support_grants (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL DEFAULT desk_tenant() REFERENCES tenants(id),
  operator_email text NOT NULL,
  reason text NOT NULL,
  granted_by uuid NOT NULL,
  created_at timestamptz NOT NULL,
  expires_at timestamptz NOT NULL,
  revoked_at timestamptz
);

------------------------------------------------------------------ products, parts and who uses them
CREATE TABLE products (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL DEFAULT desk_tenant() REFERENCES tenants(id),
  code text NOT NULL, name text NOT NULL,
  category text NOT NULL DEFAULT 'connected_product',
  description text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, code), UNIQUE (tenant_id, id)
);
CREATE TABLE product_versions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL DEFAULT desk_tenant(),
  product_id uuid NOT NULL,
  version text NOT NULL,
  released_on date,
  UNIQUE (tenant_id, product_id, version), UNIQUE (tenant_id, id),
  FOREIGN KEY (tenant_id, product_id) REFERENCES products(tenant_id, id)
);
CREATE TABLE files (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL DEFAULT desk_tenant() REFERENCES tenants(id),
  name text NOT NULL, mime text NOT NULL, size int NOT NULL, sha256 text NOT NULL, path text NOT NULL,
  uploaded_by uuid, created_at timestamptz NOT NULL,
  UNIQUE (tenant_id, id)
);
CREATE TABLE sboms (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL DEFAULT desk_tenant(),
  product_version_id uuid NOT NULL,
  file_id uuid NOT NULL,
  format text NOT NULL, spec_version text NOT NULL,
  component_count int NOT NULL, skipped int NOT NULL DEFAULT 0,
  is_current boolean NOT NULL DEFAULT true,
  uploaded_by uuid, created_at timestamptz NOT NULL,
  UNIQUE (tenant_id, id),
  FOREIGN KEY (tenant_id, product_version_id) REFERENCES product_versions(tenant_id, id),
  FOREIGN KEY (tenant_id, file_id) REFERENCES files(tenant_id, id)
);
CREATE TABLE components (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL DEFAULT desk_tenant(),
  sbom_id uuid NOT NULL,
  product_version_id uuid NOT NULL,
  ecosystem text, name text NOT NULL, version text, purl text, supplier text, licence text,
  UNIQUE (tenant_id, id),
  FOREIGN KEY (tenant_id, sbom_id) REFERENCES sboms(tenant_id, id),
  FOREIGN KEY (tenant_id, product_version_id) REFERENCES product_versions(tenant_id, id)
);
CREATE INDEX ON components (tenant_id, ecosystem, lower(name));
CREATE TABLE installed_base (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL DEFAULT desk_tenant(),
  external_id text NOT NULL,
  product_id uuid NOT NULL,
  version text,                          -- null means unknown, and is shown as unknown
  customer_name text NOT NULL, customer_contact text,
  country char(2) NOT NULL, units int NOT NULL CHECK (units >= 0),
  source text NOT NULL,
  confidence text NOT NULL CHECK (confidence IN ('confirmed','likely','unknown')),
  updated_at timestamptz NOT NULL,
  UNIQUE (tenant_id, source, external_id),
  FOREIGN KEY (tenant_id, product_id) REFERENCES products(tenant_id, id)
);

------------------------------------------------------------------ public feeds (no tenant content)
CREATE TABLE advisories (
  id text PRIMARY KEY,                   -- the CVE identifier
  title text NOT NULL, description text NOT NULL,
  severity text, cvss numeric(3,1),
  exploited_kev date, exploited_euvd date, euvd_id text, ghsa_id text,
  packages jsonb NOT NULL DEFAULT '[]',
  sources jsonb NOT NULL DEFAULT '[]',
  fetched_at timestamptz NOT NULL
);
CREATE TABLE feed_runs (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  source text NOT NULL, status text NOT NULL, items int NOT NULL DEFAULT 0,
  detail text, at timestamptz NOT NULL
);

------------------------------------------------------------------ signals and cases
CREATE TABLE signals (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL DEFAULT desk_tenant() REFERENCES tenants(id),
  source text NOT NULL CHECK (source IN ('kev','euvd','github','osv','ticket','customer','threat_intel','analyst')),
  dedupe_key text NOT NULL,
  title text NOT NULL, body text NOT NULL,
  cve text, reporter text,
  received_at timestamptz NOT NULL,
  status text NOT NULL DEFAULT 'new' CHECK (status IN ('new','in_case','dismissed')),
  dismissed_reason text, decided_by uuid,
  UNIQUE (tenant_id, dedupe_key), UNIQUE (tenant_id, id)
);
CREATE TABLE cases (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL DEFAULT desk_tenant() REFERENCES tenants(id),
  ref text NOT NULL,
  title text NOT NULL,
  kind text CHECK (kind IN ('vulnerability','incident','none')),
  kind_reason text, kind_by uuid,
  in_scope boolean, scope_reason text,
  status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','closing','closed')),
  version int NOT NULL DEFAULT 1,
  cve text,
  assignee_id uuid,
  csirt_country char(2), csirt_reason text, csirt_by uuid,
  opened_at timestamptz NOT NULL, opened_by uuid,
  close_reason text, close_requested_by uuid, closed_by uuid, closed_at timestamptz,
  UNIQUE (tenant_id, ref), UNIQUE (tenant_id, id)
);
CREATE TABLE case_links (
  tenant_id uuid NOT NULL DEFAULT desk_tenant(),
  case_id uuid NOT NULL, other_id uuid NOT NULL, reason text NOT NULL,
  created_by uuid, created_at timestamptz NOT NULL,
  PRIMARY KEY (tenant_id, case_id, other_id), CHECK (case_id <> other_id),
  FOREIGN KEY (tenant_id, case_id) REFERENCES cases(tenant_id, id),
  FOREIGN KEY (tenant_id, other_id) REFERENCES cases(tenant_id, id)
);
CREATE TABLE documents (                 -- every text in a case. Untrusted input, always.
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL DEFAULT desk_tenant(),
  case_id uuid NOT NULL, signal_id uuid,
  kind text NOT NULL, title text NOT NULL, body text NOT NULL,
  origin text NOT NULL, occurred_at timestamptz NOT NULL,
  added_by uuid, created_at timestamptz NOT NULL,
  UNIQUE (tenant_id, id),
  FOREIGN KEY (tenant_id, case_id) REFERENCES cases(tenant_id, id),
  FOREIGN KEY (tenant_id, signal_id) REFERENCES signals(tenant_id, id)
);
CREATE TABLE matches (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL DEFAULT desk_tenant(),
  case_id uuid NOT NULL, product_version_id uuid NOT NULL,
  component_name text NOT NULL, component_version text, ecosystem text,
  package_name text NOT NULL,
  method text NOT NULL CHECK (method IN ('rule','ai','person')),
  reason text NOT NULL, score numeric(4,3),
  status text NOT NULL DEFAULT 'suggested' CHECK (status IN ('suggested','confirmed','rejected')),
  decided_by uuid, decided_at timestamptz, decision_reason text,
  created_at timestamptz NOT NULL,
  UNIQUE (tenant_id, case_id, product_version_id, component_name),
  FOREIGN KEY (tenant_id, case_id) REFERENCES cases(tenant_id, id),
  FOREIGN KEY (tenant_id, product_version_id) REFERENCES product_versions(tenant_id, id)
);
CREATE TABLE facts (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL DEFAULT desk_tenant(),
  case_id uuid NOT NULL, key text NOT NULL, value jsonb NOT NULL,
  source text NOT NULL, origin text NOT NULL CHECK (origin IN ('rule','person')),
  confidence text NOT NULL DEFAULT 'confirmed',
  document_id uuid, entered_by uuid, reason text,
  created_at timestamptz NOT NULL,
  superseded_at timestamptz,
  FOREIGN KEY (tenant_id, case_id) REFERENCES cases(tenant_id, id),
  FOREIGN KEY (tenant_id, document_id) REFERENCES documents(tenant_id, id)
);
CREATE UNIQUE INDEX facts_current ON facts (tenant_id, case_id, key) WHERE superseded_at IS NULL;
CREATE TABLE findings (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL DEFAULT desk_tenant(),
  case_id uuid NOT NULL, case_version int NOT NULL, run_no int NOT NULL,
  conclusion text NOT NULL CHECK (conclusion IN ('exploited','affected','severe_incident','none','unclear')),
  summary text NOT NULL,
  claims jsonb NOT NULL, questions jsonb NOT NULL, trace jsonb NOT NULL,
  complete boolean NOT NULL, stale boolean NOT NULL DEFAULT false,
  status text NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed','accepted','changed')),
  decided_by uuid, decided_at timestamptz, decision_reason text,
  created_at timestamptz NOT NULL,
  FOREIGN KEY (tenant_id, case_id) REFERENCES cases(tenant_id, id)
);
CREATE TABLE awareness (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL DEFAULT desk_tenant(),
  case_id uuid NOT NULL,
  aware_at timestamptz NOT NULL, evidence text NOT NULL,
  status text NOT NULL CHECK (status IN ('confirmed','pending','refused','superseded')),
  set_by uuid NOT NULL, created_at timestamptz NOT NULL,
  decided_by uuid, decided_at timestamptz,
  FOREIGN KEY (tenant_id, case_id) REFERENCES cases(tenant_id, id)
);
CREATE TABLE clocks (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL DEFAULT desk_tenant(),
  case_id uuid NOT NULL, stage text NOT NULL,
  starts_at timestamptz NOT NULL, due_at timestamptz NOT NULL,
  rule_id text NOT NULL, rule_version text NOT NULL,
  state text NOT NULL DEFAULT 'running' CHECK (state IN ('running','overdue','met','met_late','stopped')),
  fired jsonb NOT NULL DEFAULT '{}', met_at timestamptz,
  UNIQUE (tenant_id, case_id, stage), UNIQUE (tenant_id, id),
  FOREIGN KEY (tenant_id, case_id) REFERENCES cases(tenant_id, id)
);
CREATE INDEX clocks_due ON clocks (tenant_id, due_at) WHERE state IN ('running','overdue');

------------------------------------------------------------------ reports, approval and filing
CREATE TABLE reports (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL DEFAULT desk_tenant(),
  case_id uuid NOT NULL,
  stage text NOT NULL CHECK (stage IN ('early_warning','notification','final_report','user_advisory')),
  revision int NOT NULL DEFAULT 1,
  schema_version text NOT NULL,
  status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','pending_approval','rejected','approved','filed')),
  ai_drafts int NOT NULL DEFAULT 0,
  drafted_by uuid, submitted_by uuid, submitted_at timestamptz,
  ai_checked_hash text,                  -- the exact wording the AI checker last read
  status_note text,
  locked_hash text, locked_content jsonb, approved_by uuid, approved_at timestamptz,
  created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL,
  UNIQUE (tenant_id, case_id, stage, revision), UNIQUE (tenant_id, id),
  FOREIGN KEY (tenant_id, case_id) REFERENCES cases(tenant_id, id),
  CHECK (status NOT IN ('approved','filed') OR (approved_by IS NOT NULL AND locked_hash IS NOT NULL)),
  CHECK (approved_by IS NULL OR approved_by IS DISTINCT FROM submitted_by)
);
CREATE TABLE report_fields (
  tenant_id uuid NOT NULL DEFAULT desk_tenant(),
  report_id uuid NOT NULL, key text NOT NULL,
  value jsonb, previous jsonb,
  origin text NOT NULL CHECK (origin IN ('rule','ai','person','empty')),
  fact_ids uuid[] NOT NULL DEFAULT '{}',
  stale boolean NOT NULL DEFAULT false, stale_reason text,
  updated_by uuid, updated_at timestamptz NOT NULL,
  PRIMARY KEY (tenant_id, report_id, key),
  FOREIGN KEY (tenant_id, report_id) REFERENCES reports(tenant_id, id)
);
CREATE TABLE report_checks (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  tenant_id uuid NOT NULL DEFAULT desk_tenant(),
  report_id uuid NOT NULL, content_hash text NOT NULL,
  kind text NOT NULL CHECK (kind IN ('rule','ai')),
  severity text NOT NULL CHECK (severity IN ('blocker','warning')),
  field text, message text NOT NULL, created_at timestamptz NOT NULL,
  FOREIGN KEY (tenant_id, report_id) REFERENCES reports(tenant_id, id)
);
CREATE TABLE approvals (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL DEFAULT desk_tenant(),
  report_id uuid NOT NULL, decision text NOT NULL CHECK (decision IN ('approved','rejected','cancelled')),
  reason_kind text, reason text, fields text[] NOT NULL DEFAULT '{}',
  content_hash text NOT NULL, decided_by uuid, decided_at timestamptz NOT NULL,
  FOREIGN KEY (tenant_id, report_id) REFERENCES reports(tenant_id, id)
);
CREATE TABLE filings (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL DEFAULT desk_tenant(),
  report_id uuid NOT NULL, receipt_ref text NOT NULL,
  filed_at timestamptz NOT NULL, filed_by uuid NOT NULL,
  proof_file_id uuid NOT NULL, content_hash text NOT NULL,
  recorded_at timestamptz NOT NULL,
  UNIQUE (tenant_id, report_id),
  FOREIGN KEY (tenant_id, report_id) REFERENCES reports(tenant_id, id),
  FOREIGN KEY (tenant_id, proof_file_id) REFERENCES files(tenant_id, id)
);
CREATE TABLE contradictions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL DEFAULT desk_tenant(),
  case_id uuid NOT NULL, report_id uuid NOT NULL,
  fact_key text NOT NULL, fields text[] NOT NULL,
  filed_value jsonb, current_value jsonb, message text NOT NULL,
  decision text CHECK (decision IN ('update_now','next_report')),
  decision_reason text, decided_by uuid, decided_at timestamptz,
  created_at timestamptz NOT NULL,
  FOREIGN KEY (tenant_id, case_id) REFERENCES cases(tenant_id, id),
  FOREIGN KEY (tenant_id, report_id) REFERENCES reports(tenant_id, id)
);

------------------------------------------------------------------ AI jobs, calls and learning
CREATE TABLE ai_jobs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL DEFAULT desk_tenant(),
  case_id uuid NOT NULL,
  step text NOT NULL CHECK (step IN ('match','investigate','draft','check')),
  stage text NOT NULL DEFAULT '', params jsonb NOT NULL DEFAULT '{}',
  status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','done','failed','stale')),
  message text, attempts int NOT NULL DEFAULT 0, requested_by uuid,
  created_at timestamptz NOT NULL, started_at timestamptz, finished_at timestamptz,
  FOREIGN KEY (tenant_id, case_id) REFERENCES cases(tenant_id, id)
);
CREATE UNIQUE INDEX ai_jobs_one_open ON ai_jobs (tenant_id, case_id, step, stage) WHERE status IN ('queued','running');
CREATE TABLE dead_letters (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  tenant_id uuid NOT NULL DEFAULT desk_tenant(),
  kind text NOT NULL, ref text NOT NULL, error text NOT NULL, created_at timestamptz NOT NULL
);
CREATE TABLE ai_calls (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL DEFAULT desk_tenant(),
  case_id uuid, step text NOT NULL, stage text NOT NULL DEFAULT '',
  provider text NOT NULL, model text NOT NULL,
  prompt text NOT NULL, prompt_hash text NOT NULL,
  response text, response_hash text,
  tokens_in int NOT NULL DEFAULT 0, tokens_out int NOT NULL DEFAULT 0,
  cost_usd numeric(12,6) NOT NULL DEFAULT 0, latency_ms int NOT NULL,
  outcome text NOT NULL,                 -- ok, invalid, guardrail, timeout, error, refusal
  guardrail jsonb NOT NULL DEFAULT '{}', case_version int, created_at timestamptz NOT NULL
);
CREATE INDEX ON ai_calls (tenant_id, created_at);
CREATE TABLE model_prices (
  model text NOT NULL, effective_from date NOT NULL,
  input_per_mtok numeric(10,4) NOT NULL, output_per_mtok numeric(10,4) NOT NULL,
  source text NOT NULL, PRIMARY KEY (model, effective_from)
);
CREATE TABLE ai_breaker (provider text PRIMARY KEY, failures int NOT NULL DEFAULT 0, open_until timestamptz);
CREATE TABLE corrections (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL DEFAULT desk_tenant(),
  case_id uuid NOT NULL, kind text NOT NULL, payload jsonb NOT NULL,
  statement text NOT NULL, reason text NOT NULL,
  made_by uuid NOT NULL, created_at timestamptz NOT NULL,
  status text NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed','accepted','refused','live','failed_test')),
  reviewed_by uuid, reviewed_at timestamptz, review_reason text,
  metric_before jsonb, metric_after jsonb, tested_at timestamptz,
  FOREIGN KEY (tenant_id, case_id) REFERENCES cases(tenant_id, id),
  CHECK (reviewed_by IS DISTINCT FROM made_by)
);

------------------------------------------------------------------ people to remind, tickets out
CREATE TABLE notices (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL DEFAULT desk_tenant(),
  user_id uuid NOT NULL, case_id uuid, level text NOT NULL, message text NOT NULL,
  dedupe_key text NOT NULL, created_at timestamptz NOT NULL, read_at timestamptz,
  UNIQUE (tenant_id, user_id, dedupe_key)
);
CREATE TABLE integrations (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL DEFAULT desk_tenant() REFERENCES tenants(id),
  kind text NOT NULL CHECK (kind IN ('github','servicenow')),
  config jsonb NOT NULL DEFAULT '{}', token_encrypted text, enabled boolean NOT NULL DEFAULT false,
  updated_by uuid, updated_at timestamptz, UNIQUE (tenant_id, kind)
);
CREATE TABLE tickets (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL DEFAULT desk_tenant(),
  case_id uuid NOT NULL, integration text NOT NULL, title text NOT NULL, body text NOT NULL,
  status text NOT NULL DEFAULT 'pending_approval' CHECK (status IN ('pending_approval','approved','sent','failed','refused')),
  external_ref text, external_url text, error text,
  requested_by uuid NOT NULL, approved_by uuid, created_at timestamptz NOT NULL, sent_at timestamptz,
  FOREIGN KEY (tenant_id, case_id) REFERENCES cases(tenant_id, id),
  CHECK (status NOT IN ('approved','sent') OR approved_by IS NOT NULL),
  CHECK (approved_by IS NULL OR approved_by <> requested_by)
);
CREATE TABLE servicenow_mock (
  sys_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL DEFAULT desk_tenant(),
  number text NOT NULL, short_description text NOT NULL, description text NOT NULL, created_at timestamptz NOT NULL
);

------------------------------------------------------------------ the ledger
CREATE TABLE ledger (
  tenant_id uuid NOT NULL DEFAULT desk_tenant() REFERENCES tenants(id),
  seq bigint NOT NULL,
  at timestamptz NOT NULL,
  actor text NOT NULL, actor_id uuid, role text NOT NULL,
  action text NOT NULL, object_type text NOT NULL, object_id text NOT NULL,
  case_id uuid,
  payload text NOT NULL,                 -- canonical JSON, hashed exactly as stored
  prev_hash text NOT NULL, hash text NOT NULL,
  PRIMARY KEY (tenant_id, seq)
);
CREATE INDEX ON ledger (tenant_id, case_id, seq);
CREATE FUNCTION refuse_change() RETURNS trigger LANGUAGE plpgsql AS
$$ BEGIN RAISE EXCEPTION '% is append-only', TG_TABLE_NAME; END $$;
CREATE TRIGGER ledger_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON ledger FOR EACH STATEMENT EXECUTE FUNCTION refuse_change();
CREATE TRIGGER ai_calls_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON ai_calls FOR EACH STATEMENT EXECUTE FUNCTION refuse_change();

------------------------------------------------------------------ operations (counts only, never case content)
CREATE TABLE tenant_health (
  tenant uuid PRIMARY KEY, name text NOT NULL,
  open_cases int NOT NULL, clocks_at_risk int NOT NULL, clocks_overdue int NOT NULL,
  jobs_waiting int NOT NULL, dead_letters int NOT NULL,
  ai_calls_24h int NOT NULL, ai_errors_24h int NOT NULL, cost_today numeric(12,6) NOT NULL, cost_cap numeric(10,4) NOT NULL,
  ledger_ok boolean, ledger_checked_at timestamptz, updated_at timestamptz NOT NULL
);
CREATE TABLE ops_alerts (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  tenant uuid, kind text NOT NULL, message text NOT NULL,
  opened_at timestamptz NOT NULL, closed_at timestamptz
);
CREATE UNIQUE INDEX ops_alerts_open ON ops_alerts (tenant, kind) WHERE closed_at IS NULL;

------------------------------------------------------------------ isolation: every table that carries a tenant
DO $$
DECLARE t text;
BEGIN
  FOR t IN SELECT table_name FROM information_schema.columns
           WHERE table_schema = 'public' AND column_name = 'tenant_id' LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant_only ON %I USING (tenant_id = desk_tenant()) WITH CHECK (tenant_id = desk_tenant())', t);
    EXECUTE format('GRANT SELECT, INSERT, UPDATE ON %I TO desk_app', t);
  END LOOP;
END $$;
ALTER TABLE tenants ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenants FORCE ROW LEVEL SECURITY;
CREATE POLICY own_tenant ON tenants FOR ALL TO desk_app USING (id = desk_tenant()) WITH CHECK (id = desk_tenant());
CREATE POLICY owner_directory ON tenants FOR ALL TO CURRENT_USER USING (true) WITH CHECK (true);
GRANT SELECT ON tenants TO desk_app;
GRANT UPDATE (ai_enabled, daily_cost_cap, timezone, legal_name, address, contact_email, main_establishment, establishment_basis) ON tenants TO desk_app;

-- append-only and narrow grants
REVOKE UPDATE ON ledger, ai_calls, approvals, filings, files, case_links FROM desk_app;
GRANT DELETE ON sessions, report_checks TO desk_app;
GRANT SELECT, INSERT, UPDATE ON advisories, feed_runs, ai_breaker, tenant_health, ops_alerts TO desk_app;
GRANT SELECT ON model_prices TO desk_app;

-- The only two questions that may be asked before a tenant is known. They return ids, nothing else.
CREATE FUNCTION tenant_id_for(p_slug text) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS
$$ SELECT id FROM tenants WHERE slug = p_slug $$;
CREATE FUNCTION all_tenant_ids(p_kind text) RETURNS SETOF uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS
$$ SELECT id FROM tenants WHERE kind = p_kind ORDER BY slug $$;
REVOKE ALL ON FUNCTION tenant_id_for(text), all_tenant_ids(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION tenant_id_for(text), all_tenant_ids(text) TO desk_app;
