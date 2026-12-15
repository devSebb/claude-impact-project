# Ops cockpit backend: Chief of Staff + four Postgres roles on the gestalt DB

All data is fictional. Nothing here sends anything: drafts are DB rows with `meta.sent = false`.

## What is built and tested (Dec 14)

- **`db/schema.sql` + `db/setup.sh`** (repo root): stand up the shared `gestalt` DB from a fresh clone, or upgrade the VM's live DB in place without dropping anything. There are four QWELL roles, and each **logs in as itself**:

  | Role | Reads | Writes (enforced by Postgres RLS, not app code) |
  | --- | --- | --- |
  | `chief_of_staff` | everything | plans (want/requirement/trace_link/node/edge), its own digest and escalation artifacts, and **assignments: the only role that can delegate** |
  | `finance` | everything | only its own `artifact` and `finding` rows; may close only its own assignments |
  | `operations` | everything | only its own `artifact` and `finding` rows, plus the curation tables (hourly curation) |
  | `redteam` | everything | **findings only**: `finding`, and `curation_finding` with `kind='review'` |

  Every write fires the append-only `audit_log` trigger (actor = the login role); `audit_log` can't be updated or deleted. `setup.sh` ends with a 14-line self-check (allowed writes succeed, out-of-role writes are refused), all PASS on the VM.
- **`metrics.py`**: every number is recomputed from `data/`, and every figure spec carries source, as-of date, definition and denominator. Activation counts equal `GET /org/activation` (checked for Oct 4, Nov 15 and Dec 13).
- **`roles.py`**: `ChiefOfStaff.handle(text)` plans, INSERTs an `assignment` per step (the spawn), and the assigned role does the work on its own connection. Every figure is then re-checked by `redteam`. Finance handles gift notices (it reuses `prototypes/gift-notice` parsing and dedup), gift dedup across platform exports and the ledger. Operations handles the funnel, activation, stuck points, the never-activated list, the A/B cohort, and a first task with reasons. Redteam sweeps check dedup, denominators, the three pause types, nothing sent, A/B overclaims and research leaks. `send_to_operations()` queues a record for operations.
- **`curator.py`**: the ops curation (dedup + insights + A/B), run **as operations**. It fixes two defects in the VM's `gestalt/ops/ops_curator.py`:
  - That script merged monthly gifts as duplicates (it read no BetterUnite date). It reported 21–44 groups; the real count is 2 duplicate rows ($45).
  - It labelled an A/A split as a treatment. Here the arms are reported as an A/A baseline.

## Not built yet

The two-pane web UI (chat + live figures), the HTTP server, the hourly scheduler, and the "Send to Operations" button in `design-system/sample.html`. The functions they would call exist (`ChiefOfStaff.handle`, `ChiefOfStaff.send_to_operations`, `curator.run`).

## Run

```bash
bash db/setup.sh                                   # needs local PostgreSQL + sudo; ends "SETUP OK"
python3 -m pip install psycopg2-binary             # if psycopg2 is missing
cd prototypes/ops-cockpit
python3 curator.py                                 # one curation run as `operations`
python3 -c "from roles import ChiefOfStaff as C; print(C().handle('red team all')['reply'])"
python3 -c "from roles import ChiefOfStaff as C; print(C().handle('digest for Clayton')['reply'])"
```

Integrity trail: `PGPASSWORD=redteam-local psql -h 127.0.0.1 -U redteam -d gestalt -c "SELECT id, actor_role, action, target_table FROM audit_log ORDER BY id DESC LIMIT 20"`
