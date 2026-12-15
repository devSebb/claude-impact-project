-- =============================================================================
-- db/schema.sql — the gestalt database, as the QWELL ops cockpit uses it. IDEMPOTENT.
-- =============================================================================
-- WHAT THIS IS
--   The same schema as the shared `gestalt` DB on the build VM (~/hackathon/gestalt/schema.sql
--   + ~/hackathon/gestalt/ops/migrate*.sql), plus the three QWELL operations roles, brought
--   into this repo so a fresh clone can stand up an identical database. Applied by db/setup.sh.
--
-- SAFE TO RE-RUN ON THE LIVE DB
--   Everything is CREATE ... IF NOT EXISTS / CREATE OR REPLACE / DROP POLICY IF EXISTS.
--   No table is dropped and no row is deleted. (The VM's ops/migrate_fix.sql DROPs cohort;
--   this file does not: it creates cohort in its final shape only if it is missing.)
--
-- THE THREE QWELL OPERATIONS ROLES (each LOGs IN AS ITSELF; passwords set by db/setup.sh)
--   chief_of_staff  The ops lead's / Clayton's front door. Reads everything. Writes plans:
--                   campaign, want, requirement, component, spec, trace_link, node, edge,
--                   its OWN artifacts (plan, digest, escalation) and is the ONLY role that
--                   can INSERT an assignment (= delegate / spawn work).
--   finance         Gift intake + the gift ledger. Reads everything. Writes ONLY artifact and
--                   finding rows it owns (created_by_role = role = 'finance'), and may mark
--                   its OWN assignments' status/meta. Cannot touch operations' rows.
--   operations      The volunteer journey. Same shape as finance, owning role 'operations'.
--                   Cannot touch finance's rows. Also runs the hourly ops curation (dedup +
--                   insights + A/B), so it may INSERT curation_run / curation_finding
--                   (kind dup|insight|ab) / cohort rows it owns.
--   redteam         Adversarially CHECKS the other three. Reads everything; writes ONLY findings:
--                   finding rows and curation_finding rows with kind = 'review'. Never acts, never
--                   sends. (Same role name as the legacy framework redteam, now with its own login.)
--   "Owns" is enforced by RLS WITH CHECK (created_by_role = current_user AND role = current_user),
--   so a finance connection cannot even INSERT a row labelled as operations, and UPDATE ... USING
--   (created_by_role = current_user) hides the other role's rows from its updates.
--
-- LEGACY FRAMEWORK ROLES (kept unchanged so the original gestalt scripts still run)
--   director (full write) / doer (build + curation tables) / redteam (finding only), reached via
--   the `cockpit` login + SET ROLE. ~/hackathon/gestalt/ops/ops_curator.py writes the curation
--   tables as `doer`; the three QWELL roles READ that output.
--
-- INTEGRITY: audit_log is append-only. SECURITY DEFINER triggers write one row per INSERT/UPDATE
--   on every content table (actor = SET ROLE value, else the login role); UPDATE/DELETE on
--   audit_log raise, and no role holds INSERT/UPDATE/DELETE on it.
-- =============================================================================

-- ---------- roles (RBAC). LOGIN + passwords are set by db/setup.sh, not here. ----------
DO $$ BEGIN CREATE ROLE director NOLOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END $$;
DO $$ BEGIN CREATE ROLE doer     NOLOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END $$;
DO $$ BEGIN CREATE ROLE redteam  NOLOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END $$;
DO $$ BEGIN CREATE ROLE chief_of_staff NOLOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END $$;
DO $$ BEGIN CREATE ROLE finance        NOLOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END $$;
DO $$ BEGIN CREATE ROLE operations     NOLOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END $$;
DO $$ BEGIN CREATE ROLE cockpit LOGIN PASSWORD 'cockpit'; EXCEPTION WHEN duplicate_object THEN NULL; END $$;
GRANT director TO cockpit;
GRANT doer     TO cockpit;
GRANT redteam  TO cockpit;

-- ---------- product kinds ----------
DO $$ BEGIN
  CREATE TYPE product_kind AS ENUM
    ('fundraising','cash_flow','project_management','scenario_evaluator','financial_model');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;
ALTER TYPE product_kind ADD VALUE IF NOT EXISTS 'impact_dashboard';
ALTER TYPE product_kind ADD VALUE IF NOT EXISTS 'org_operations';

-- ---------- content tables (each carries meta jsonb + created_by_role) ----------
CREATE TABLE IF NOT EXISTS campaign (
  id serial PRIMARY KEY, name text NOT NULL, product_kind product_kind NOT NULL,
  status text DEFAULT 'draft', meta jsonb DEFAULT '{}'::jsonb, created_by_role text DEFAULT current_user);

CREATE TABLE IF NOT EXISTS want (
  id serial PRIMARY KEY, campaign_id int REFERENCES campaign(id), text text,
  source text, confidence text, meta jsonb DEFAULT '{}'::jsonb, created_by_role text DEFAULT current_user);

CREATE TABLE IF NOT EXISTS requirement (
  id serial PRIMARY KEY, campaign_id int REFERENCES campaign(id), statement text,
  kind text, owner text, meta jsonb DEFAULT '{}'::jsonb, created_by_role text DEFAULT current_user);

CREATE TABLE IF NOT EXISTS component (
  id serial PRIMARY KEY, campaign_id int REFERENCES campaign(id), name text,
  meta jsonb DEFAULT '{}'::jsonb, created_by_role text DEFAULT current_user);

CREATE TABLE IF NOT EXISTS spec (
  id serial PRIMARY KEY, campaign_id int REFERENCES campaign(id), statement text,
  meta jsonb DEFAULT '{}'::jsonb, created_by_role text DEFAULT current_user);

CREATE TABLE IF NOT EXISTS trace_link (
  id serial PRIMARY KEY, campaign_id int REFERENCES campaign(id),
  from_type text, from_id int, to_type text, to_id int, link_kind text,
  meta jsonb DEFAULT '{}'::jsonb, created_by_role text DEFAULT current_user);

CREATE TABLE IF NOT EXISTS node (
  id serial PRIMARY KEY, campaign_id int REFERENCES campaign(id), kind text, label text,
  meta jsonb DEFAULT '{}'::jsonb, created_by_role text DEFAULT current_user);

CREATE TABLE IF NOT EXISTS edge (
  id serial PRIMARY KEY, campaign_id int REFERENCES campaign(id),
  from_node int REFERENCES node(id), to_node int REFERENCES node(id), kind text,
  meta jsonb DEFAULT '{}'::jsonb, created_by_role text DEFAULT current_user);

CREATE TABLE IF NOT EXISTS assignment (
  id serial PRIMARY KEY, campaign_id int REFERENCES campaign(id), task text,
  assigned_role text, status text DEFAULT 'open', meta jsonb DEFAULT '{}'::jsonb,
  created_by_role text DEFAULT current_user);

CREATE TABLE IF NOT EXISTS finding (
  id serial PRIMARY KEY, campaign_id int REFERENCES campaign(id), target_type text,
  target_id int, severity text, note text, meta jsonb DEFAULT '{}'::jsonb,
  created_by_role text DEFAULT current_user);

CREATE TABLE IF NOT EXISTS artifact (
  id serial PRIMARY KEY, campaign_id int REFERENCES campaign(id), role text, kind text,
  uri_or_text text, meta jsonb DEFAULT '{}'::jsonb, created_by_role text DEFAULT current_user);

CREATE TABLE IF NOT EXISTS metadata_registry (
  table_name text, field text, semantics text, example text,
  PRIMARY KEY (table_name, field));

CREATE TABLE IF NOT EXISTS audit_log (
  id bigserial PRIMARY KEY, ts timestamptz DEFAULT now(), actor_role text DEFAULT current_user,
  action text, target_table text, target_id int, detail jsonb);

-- ---------- curation tables (ops curator output; from gestalt/ops/migrate*.sql) ----------
CREATE TABLE IF NOT EXISTS curation_run (
  id bigserial PRIMARY KEY, ran_at timestamptz DEFAULT now(),
  summary jsonb DEFAULT '{}'::jsonb, created_by_role text DEFAULT current_user);
CREATE TABLE IF NOT EXISTS curation_finding (
  id bigserial PRIMARY KEY, run_id bigint REFERENCES curation_run(id),
  kind text CHECK (kind IN ('dup','insight','ab','review')), subject text,
  detail jsonb DEFAULT '{}'::jsonb, created_by_role text DEFAULT current_user,
  UNIQUE (run_id, kind, subject));
CREATE TABLE IF NOT EXISTS cohort (
  id bigserial PRIMARY KEY, person_id text UNIQUE, arm text, treatment text,
  assigned_at timestamptz DEFAULT now(), outcome text, created_by_role text DEFAULT current_user);

-- ---------- inter-agent messages (role -> role; the ops lead's words are recorded by chief_of_staff) ----------
-- Nothing here is ever delivered outside the DB: a message is a row the other role reads.
CREATE TABLE IF NOT EXISTS agent_message (
  id bigserial PRIMARY KEY, ts timestamptz DEFAULT now(), thread_id text NOT NULL,
  from_role text NOT NULL CHECK (from_role IN ('ops_lead','chief_of_staff','finance','operations','redteam')),
  to_role   text NOT NULL CHECK (to_role   IN ('ops_lead','chief_of_staff','finance','operations','redteam')),
  body text NOT NULL, meta jsonb DEFAULT '{}'::jsonb, created_by_role text DEFAULT current_user);
CREATE INDEX IF NOT EXISTS agent_message_thread ON agent_message(thread_id, id);

-- ---------- financial model (the FINANCE role's donations-in vs spending-out model) ----------
-- One snapshot per refresh (the whole computed model as JSON) + one row per headline metric, each with
-- its source and denominator. Only finance writes them (RLS below); everyone reads; both audited.
CREATE TABLE IF NOT EXISTS financial_snapshot (
  id bigserial PRIMARY KEY, computed_at timestamptz DEFAULT now(), period text, as_of text,
  model jsonb NOT NULL, fictional boolean NOT NULL DEFAULT true, created_by_role text DEFAULT current_user);
CREATE TABLE IF NOT EXISTS finance_metric (
  id bigserial PRIMARY KEY, snapshot_id bigint NOT NULL REFERENCES financial_snapshot(id),
  key text NOT NULL, label text, value numeric, unit text, period text,
  source text NOT NULL, definition text, denominator text NOT NULL,
  created_by_role text DEFAULT current_user, UNIQUE (snapshot_id, key));

-- widen the kind check on an existing DB (the VM table was created with dup|insight|ab only)
ALTER TABLE curation_finding DROP CONSTRAINT IF EXISTS curation_finding_kind_check;
ALTER TABLE curation_finding ADD CONSTRAINT curation_finding_kind_check
  CHECK (kind IN ('dup','insight','ab','review'));

-- ---------- trace matrix view (wants -> requirements coverage) ----------
CREATE OR REPLACE VIEW trace_matrix AS
SELECT w.campaign_id, w.id AS want_id, w.text AS want,
       r.id AS requirement_id, r.statement AS requirement,
       tl.to_type AS downstream_type, tl.to_id AS downstream_id
FROM want w
LEFT JOIN trace_link tl ON tl.from_type = 'want' AND tl.from_id = w.id
LEFT JOIN requirement r ON tl.to_type  = 'requirement' AND tl.to_id = r.id;

-- ---------- integrity: append-only audit trail ----------
CREATE OR REPLACE FUNCTION audit_write() RETURNS trigger
  LANGUAGE plpgsql SECURITY DEFINER AS $$
DECLARE actor text;
BEGIN
  -- SECURITY DEFINER keeps roles from writing audit_log directly, but switches current_user to
  -- the definer. The real actor is the SET ROLE value (legacy `cockpit` login) or, for the
  -- per-role logins the ops cockpit uses, the session user itself.
  actor := current_setting('role', true);
  IF actor IS NULL OR actor = 'none' THEN actor := session_user; END IF;
  INSERT INTO audit_log(actor_role, action, target_table, target_id, detail)
  VALUES (actor, TG_OP, TG_TABLE_NAME, NEW.id, to_jsonb(NEW));
  RETURN NEW;
END $$;

CREATE OR REPLACE FUNCTION no_mod() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'audit_log is append-only'; END $$;

DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['campaign','want','requirement','component','spec','trace_link',
                           'node','edge','assignment','finding','artifact','agent_message',
                           'financial_snapshot','finance_metric'] LOOP
    EXECUTE format('DROP TRIGGER IF EXISTS audit_%1$s ON %1$s', t);
    EXECUTE format('CREATE TRIGGER audit_%1$s AFTER INSERT OR UPDATE ON %1$s
                    FOR EACH ROW EXECUTE FUNCTION audit_write()', t);
  END LOOP;
  -- curation tables keep the trigger names the VM's ops/migrate.sql gave them
  FOREACH t IN ARRAY ARRAY['curation_run','curation_finding','cohort'] LOOP
    EXECUTE format('DROP TRIGGER IF EXISTS aud_%1$s ON %1$s', t);
    EXECUTE format('CREATE TRIGGER aud_%1$s AFTER INSERT OR UPDATE ON %1$s
                    FOR EACH ROW EXECUTE FUNCTION audit_write()', t);
  END LOOP;
END $$;

DROP TRIGGER IF EXISTS audit_no_mod ON audit_log;
CREATE TRIGGER audit_no_mod BEFORE UPDATE OR DELETE ON audit_log
  FOR EACH ROW EXECUTE FUNCTION no_mod();


-- ---------- grants (coarse table layer) ----------
GRANT USAGE ON SCHEMA public TO director, doer, redteam, chief_of_staff, finance, operations;
-- legacy framework roles (unchanged behaviour)
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA public TO director, doer, redteam;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO director, doer, redteam;
-- QWELL roles: read everything, write only what their job needs (RLS narrows it further)
GRANT SELECT ON ALL TABLES IN SCHEMA public TO chief_of_staff, finance, operations;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO chief_of_staff, finance, operations;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON ALL TABLES IN SCHEMA public FROM chief_of_staff, finance, operations;
GRANT INSERT, UPDATE ON campaign, want, requirement, component, spec, trace_link, node, edge,
                        assignment, artifact TO chief_of_staff;
GRANT INSERT, UPDATE ON artifact, finding TO finance, operations;
GRANT UPDATE (status, meta) ON assignment TO finance, operations;   -- mark own work done, nothing else
GRANT INSERT ON curation_run, curation_finding, cohort TO operations;  -- the hourly ops curation
GRANT INSERT ON finding, curation_finding TO redteam;                 -- redteam writes findings only
GRANT INSERT ON agent_message TO chief_of_staff, finance, operations, redteam;  -- inter-agent messages
GRANT INSERT ON financial_snapshot, finance_metric TO finance;                  -- the financial model
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON financial_snapshot, finance_metric FROM doer, redteam;
-- audit_log: read only for every role (rows arrive only via the SECURITY DEFINER trigger).
-- MUST come after the broad GRANT above, or a re-run would hand INSERT/UPDATE on audit_log back
-- and any role could forge or rewrite audit rows.
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON audit_log
  FROM PUBLIC, director, doer, redteam, chief_of_staff, finance, operations;
GRANT SELECT ON audit_log TO director, doer, redteam, chief_of_staff, finance, operations;

-- ---------- Row-Level Security (the fine, per-role layer; THIS is the demo) ----------
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['campaign','want','requirement','component','spec','trace_link',
                           'node','edge','assignment','finding','artifact','metadata_registry',
                           'curation_run','curation_finding','cohort','agent_message',
                           'financial_snapshot','finance_metric'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS p_director ON %I', t);
    EXECUTE format('CREATE POLICY p_director ON %I FOR ALL TO director USING (true) WITH CHECK (true)', t);
    -- every other role may READ everything
    EXECUTE format('DROP POLICY IF EXISTS p_read ON %I', t);
    EXECUTE format('CREATE POLICY p_read ON %I FOR SELECT TO doer, redteam, chief_of_staff, finance, operations USING (true)', t);
  END LOOP;
END $$;

-- legacy doer: build tables + curation tables (the ops curator writes as doer)
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['campaign','want','requirement','component','spec','trace_link',
                           'node','edge','assignment','artifact',
                           'curation_run','curation_finding','cohort'] LOOP
    EXECUTE format('DROP POLICY IF EXISTS p_doer_write ON %I', t);
    EXECUTE format('CREATE POLICY p_doer_write ON %I FOR INSERT TO doer WITH CHECK (true)', t);
    EXECUTE format('DROP POLICY IF EXISTS p_doer_update ON %I', t);
    EXECUTE format('CREATE POLICY p_doer_update ON %I FOR UPDATE TO doer USING (true) WITH CHECK (true)', t);
  END LOOP;
END $$;
-- legacy redteam: finding only
DROP POLICY IF EXISTS p_redteam_finding ON finding;
CREATE POLICY p_redteam_finding ON finding FOR INSERT TO redteam WITH CHECK (true);

-- chief_of_staff: the planning tables + assignments (the ONLY QWELL role that can delegate)
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['campaign','want','requirement','component','spec','trace_link',
                           'node','edge','assignment'] LOOP
    EXECUTE format('DROP POLICY IF EXISTS p_cos_insert ON %I', t);
    EXECUTE format('CREATE POLICY p_cos_insert ON %I FOR INSERT TO chief_of_staff WITH CHECK (true)', t);
    EXECUTE format('DROP POLICY IF EXISTS p_cos_update ON %I', t);
    EXECUTE format('CREATE POLICY p_cos_update ON %I FOR UPDATE TO chief_of_staff USING (true) WITH CHECK (true)', t);
  END LOOP;
END $$;

-- artifact: each QWELL role writes and updates ONLY its own rows (plan/digest, gift ledger, volunteer drafts)
DROP POLICY IF EXISTS p_own_artifact_insert ON artifact;
CREATE POLICY p_own_artifact_insert ON artifact FOR INSERT TO chief_of_staff, finance, operations
  WITH CHECK (created_by_role = current_user AND role = current_user);
DROP POLICY IF EXISTS p_own_artifact_update ON artifact;
CREATE POLICY p_own_artifact_update ON artifact FOR UPDATE TO chief_of_staff, finance, operations
  USING (created_by_role = current_user) WITH CHECK (created_by_role = current_user AND role = current_user);

-- finding: finance and operations file findings on their own domain; owner-only, like artifacts
DROP POLICY IF EXISTS p_own_finding_insert ON finding;
CREATE POLICY p_own_finding_insert ON finding FOR INSERT TO finance, operations
  WITH CHECK (created_by_role = current_user);
DROP POLICY IF EXISTS p_own_finding_update ON finding;
CREATE POLICY p_own_finding_update ON finding FOR UPDATE TO finance, operations
  USING (created_by_role = current_user) WITH CHECK (created_by_role = current_user);

-- assignment: finance/operations may close ONLY work assigned to them (column grant = status, meta)
DROP POLICY IF EXISTS p_assignee_update ON assignment;
CREATE POLICY p_assignee_update ON assignment FOR UPDATE TO finance, operations
  USING (assigned_role = current_user) WITH CHECK (assigned_role = current_user);

-- operations: the hourly curation run (owner-only rows; never kind='review')
DROP POLICY IF EXISTS p_ops_curation_run ON curation_run;
CREATE POLICY p_ops_curation_run ON curation_run FOR INSERT TO operations
  WITH CHECK (created_by_role = current_user);
DROP POLICY IF EXISTS p_ops_curation_finding ON curation_finding;
CREATE POLICY p_ops_curation_finding ON curation_finding FOR INSERT TO operations
  WITH CHECK (created_by_role = current_user AND kind IN ('dup','insight','ab'));
DROP POLICY IF EXISTS p_ops_cohort ON cohort;
CREATE POLICY p_ops_cohort ON cohort FOR INSERT TO operations
  WITH CHECK (created_by_role = current_user);

-- finance: the financial model (owner-only rows; snapshots are append-only: no UPDATE policy)
DROP POLICY IF EXISTS p_fin_snapshot ON financial_snapshot;
CREATE POLICY p_fin_snapshot ON financial_snapshot FOR INSERT TO finance
  WITH CHECK (created_by_role = current_user);
DROP POLICY IF EXISTS p_fin_metric ON finance_metric;
CREATE POLICY p_fin_metric ON finance_metric FOR INSERT TO finance
  WITH CHECK (created_by_role = current_user);

-- redteam: review findings in curation_finding (its only other write besides finding)
DROP POLICY IF EXISTS p_redteam_review ON curation_finding;
CREATE POLICY p_redteam_review ON curation_finding FOR INSERT TO redteam
  WITH CHECK (kind = 'review' AND created_by_role = current_user);

-- agent_message: every QWELL role may post, but only AS ITSELF (from_role = login role).
-- chief_of_staff alone may also record the ops lead's words (from_role = 'ops_lead').
-- No UPDATE policy: messages are never edited (the audit trigger also keeps a copy).
DROP POLICY IF EXISTS p_msg_insert ON agent_message;
CREATE POLICY p_msg_insert ON agent_message FOR INSERT TO chief_of_staff, finance, operations, redteam
  WITH CHECK (created_by_role = current_user
              AND (from_role = current_user OR (current_user = 'chief_of_staff' AND from_role = 'ops_lead')));

-- ---------- metadata registry entries for what the ops cockpit stores ----------
INSERT INTO metadata_registry (table_name, field, semantics, example) VALUES
  ('artifact', 'kind=figure', 'a workspace figure: meta.spec is the chart (data, source, as_of, definition, denominator)', '{"spec":{"kind":"hbar"}}'),
  ('artifact', 'kind=note', 'a workspace note written by a role in reply to the ops lead', '{"request_id":"..."}'),
  ('artifact', 'kind=gift_record', 'finance: a gift parsed from a pasted notice; meta.fields + meta.source; meta.status draft|duplicate', '{"fields":{"reference":"DEMO-017"}}'),
  ('artifact', 'kind=draft_message', 'a message DRAFT for a person to approve; never sent (meta.sent=false)', '{"sent":false}'),
  ('artifact', 'kind=digest', 'chief_of_staff: the one short digest for Clayton', '{"as_of":"2026-12-13"}'),
  ('artifact', 'kind=escalation', 'chief_of_staff: a decision that needs a person, with owner', '{"owner":"Clayton Gibson"}'),
  ('assignment', 'meta.request', 'the ops lead''s words that made the chief_of_staff delegate this task', '{"request":"..."}'),
  ('agent_message', 'row', 'a message between roles (or the ops lead via chief_of_staff); never leaves the DB', '{"thread_id":"T-..."}'),
  ('curation_finding', 'kind=review', 'redteam: an adversarial check of another role''s output; detail.verdict pass|fail, detail.checked_role', '{"verdict":"fail"}'),
  ('financial_snapshot', 'model', 'finance: the whole donations-in vs spending-out model (fictional pack data), recomputed on refresh', '{"period":"FY2026"}'),
  ('finance_metric', 'row', 'finance: one headline figure of a snapshot, with source + definition + denominator', '{"key":"total_raised"}'),
  ('_model', 'qwell_roles', 'chief_of_staff plans + delegates; finance owns gift rows; operations owns volunteer rows + runs curation; redteam reads all, writes findings only', 'chief_of_staff|finance|operations|redteam')
ON CONFLICT (table_name, field) DO UPDATE SET semantics = EXCLUDED.semantics, example = EXCLUDED.example;
