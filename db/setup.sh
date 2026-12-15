#!/usr/bin/env bash
# =============================================================================
# db/setup.sh — stand up (or upgrade in place) the `gestalt` Postgres DB for the ops cockpit.
# =============================================================================
# WHAT IT DOES (idempotent: safe to run again on the live VM DB; it never drops data)
#   1. Creates database `gestalt` if it does not exist (on the VM it already does: we REUSE it).
#   2. Applies db/schema.sql: tables, curation tables, audit triggers, grants, RLS policies.
#   3. Turns the four QWELL operations roles into LOGIN roles with their own passwords, so each
#      role connects as ITSELF and Postgres (not app code) enforces what it may write:
#        chief_of_staff (plans + the only one that delegates), finance (gift rows), operations
#        (volunteer rows + hourly curation), redteam (reads all, writes findings only).
#      The legacy director/doer roles are left as they were (NOLOGIN, reached via `cockpit`).
#   4. Prints an RLS self-check: allowed writes succeed, forbidden writes are refused.
#
# NEEDS: PostgreSQL 14+ running locally, and a way to run psql as the superuser.
#   Default: `sudo -u postgres psql`. Override with PSQL_SUPER, e.g.
#     PSQL_SUPER="psql -h localhost -U postgres" bash db/setup.sh
#
# PASSWORDS: local demo defaults are "<role>-local". Override with env vars
#   GESTALT_PW_CHIEF_OF_STAFF, GESTALT_PW_FINANCE, GESTALT_PW_OPERATIONS, GESTALT_PW_REDTEAM
#   (and give the same values to the cockpit server). The DB listens on 127.0.0.1 only;
#   never reuse these passwords anywhere real.
#
# USAGE (from the repo root):   bash db/setup.sh
# =============================================================================
set -euo pipefail
cd "$(dirname "$0")/.."

export PGOPTIONS="${PGOPTIONS:--c client_min_messages=warning}"  # hide harmless "does not exist, skipping" notices
DB="${GESTALT_DB:-gestalt}"
PSQL_SUPER="${PSQL_SUPER:-sudo -u postgres psql}"
PW_CHIEF="${GESTALT_PW_CHIEF_OF_STAFF:-chief_of_staff-local}"
PW_FINANCE="${GESTALT_PW_FINANCE:-finance-local}"
PW_OPERATIONS="${GESTALT_PW_OPERATIONS:-operations-local}"
PW_REDTEAM="${GESTALT_PW_REDTEAM:-redteam-local}"

say() { printf '\n== %s\n' "$1"; }

say "1/4 database '$DB'"
if $PSQL_SUPER -d postgres -Atc "SELECT 1 FROM pg_database WHERE datname='$DB'" | grep -q 1; then
  echo "exists: reusing it (no data is dropped)"
else
  $PSQL_SUPER -d postgres -c "CREATE DATABASE $DB"
fi

say "2/4 schema (db/schema.sql)"
$PSQL_SUPER -d "$DB" -v ON_ERROR_STOP=1 -q -f db/schema.sql
echo "applied"

say "3/4 per-role logins"
# psql variables (:'name') quote the passwords safely; nothing is interpolated into SQL by bash.
$PSQL_SUPER -d "$DB" -v ON_ERROR_STOP=1 -q \
  -v pw_chief="$PW_CHIEF" -v pw_finance="$PW_FINANCE" -v pw_operations="$PW_OPERATIONS" -v pw_redteam="$PW_REDTEAM" \
  -v db="$DB" <<'SQL'
ALTER ROLE chief_of_staff LOGIN PASSWORD :'pw_chief';
ALTER ROLE finance        LOGIN PASSWORD :'pw_finance';
ALTER ROLE operations     LOGIN PASSWORD :'pw_operations';
ALTER ROLE redteam        LOGIN PASSWORD :'pw_redteam';
GRANT CONNECT ON DATABASE :"db" TO chief_of_staff, finance, operations, redteam;
SQL
echo "chief_of_staff, finance, operations, redteam can log in on 127.0.0.1"

say "4/4 RLS self-check (each line opens its OWN connection as that role)"
check() {  # role password expect sql
  local out
  out=$(PGPASSWORD="$2" psql -h 127.0.0.1 -U "$1" -d "$DB" -Atc "BEGIN; $4; ROLLBACK;" 2>&1) && got=allowed || got=refused
  printf '  %-5s %-14s %-90s -> %s\n' "$([ "$got" = "$3" ] && echo PASS || echo FAIL)" "$1" "$4" "$got"
  [ "$got" = "$3" ]
}
ok=0
check chief_of_staff "$PW_CHIEF"      allowed "INSERT INTO assignment(task,assigned_role) VALUES ('selfcheck','finance')" || ok=1
check finance        "$PW_FINANCE"    refused "INSERT INTO assignment(task,assigned_role) VALUES ('selfcheck','finance')" || ok=1
check finance        "$PW_FINANCE"    allowed "INSERT INTO artifact(role,kind) VALUES ('finance','selfcheck')"           || ok=1
check finance        "$PW_FINANCE"    refused "INSERT INTO artifact(role,kind) VALUES ('operations','selfcheck')"        || ok=1
check operations     "$PW_OPERATIONS" allowed "INSERT INTO finding(note) VALUES ('selfcheck')"                           || ok=1
check operations     "$PW_OPERATIONS" refused "INSERT INTO artifact(role,kind,created_by_role) VALUES ('operations','selfcheck','finance')" || ok=1
check operations     "$PW_OPERATIONS" refused "INSERT INTO want(text) VALUES ('selfcheck')"                              || ok=1
check operations     "$PW_OPERATIONS" refused "UPDATE audit_log SET actor_role='x'"                                      || ok=1
check operations     "$PW_OPERATIONS" allowed "INSERT INTO curation_run(summary) VALUES ('{}')"                          || ok=1
check redteam        "$PW_REDTEAM"    allowed "INSERT INTO finding(note) VALUES ('selfcheck')"                           || ok=1
check redteam        "$PW_REDTEAM"    allowed "INSERT INTO curation_finding(kind,subject) VALUES ('review','selfcheck')" || ok=1
check redteam        "$PW_REDTEAM"    refused "INSERT INTO curation_finding(kind,subject) VALUES ('dup','selfcheck')"    || ok=1
check redteam        "$PW_REDTEAM"    refused "INSERT INTO artifact(role,kind) VALUES ('redteam','selfcheck')"           || ok=1
check redteam        "$PW_REDTEAM"    refused "INSERT INTO assignment(task,assigned_role) VALUES ('selfcheck','redteam')" || ok=1
check redteam        "$PW_REDTEAM"    allowed "INSERT INTO agent_message(thread_id,from_role,to_role,body) VALUES ('t','redteam','finance','x')" || ok=1
check finance        "$PW_FINANCE"    refused "INSERT INTO agent_message(thread_id,from_role,to_role,body) VALUES ('t','operations','redteam','x')" || ok=1
check operations     "$PW_OPERATIONS" refused "INSERT INTO agent_message(thread_id,from_role,to_role,body) VALUES ('t','ops_lead','chief_of_staff','x')" || ok=1
check chief_of_staff "$PW_CHIEF"      allowed "INSERT INTO agent_message(thread_id,from_role,to_role,body) VALUES ('t','ops_lead','chief_of_staff','x')" || ok=1
check finance        "$PW_FINANCE"    allowed "INSERT INTO financial_snapshot(model) VALUES ('{}')"                       || ok=1
check operations     "$PW_OPERATIONS" refused "INSERT INTO financial_snapshot(model) VALUES ('{}')"                       || ok=1
check chief_of_staff "$PW_CHIEF"      refused "INSERT INTO financial_snapshot(model) VALUES ('{}')"                       || ok=1
echo "  (each check runs inside BEGIN ... ROLLBACK, so nothing is left behind)"
[ $ok -eq 0 ] && echo "SETUP OK" || { echo "SETUP FINISHED WITH FAILED CHECKS"; exit 1; }
