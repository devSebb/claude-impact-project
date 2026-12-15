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

## Cockpit UI + inter-agent messages

- `python3 prototypes/ops-cockpit/server.py` serves http://127.0.0.1:8810.
  - **Start discussion with Chief of Staff** opens a new thread (an `agent_message` from the ops lead to chief_of_staff), and the Chief of Staff replies with a brief.
  - Each request is delegated: chief_of_staff → role ("Assignment #N"), then role → chief_of_staff ("done ..."). The redteam flags failed checks to the checked role in the `redteam-findings` thread.
  - The right pane shows the four roles (the one that wrote most recently is highlighted), inter-agent messages, the work queue, findings and the audit trail.
- `agent_message` (from_role, to_role, body, ts, thread_id) is RLS-protected: a role can post only as itself, only chief_of_staff can record the ops lead's words, nothing is ever edited, and every row is audited.
- **Send to Operations** in `design-system/sample.html`: open http://127.0.0.1:8810/design-system/sample.html and click it. The chief_of_staff queues an `assignment` for role=operations with the record key and a short context (audited).
- Hourly curation: the server runs `curator.run()` as operations every `OPS_CURATE_EVERY` seconds (default 3600; set it to 0 to turn it off).
- `ops_workflow.py --approver "<person>"`: operations runs the gift-notice minimum demo (plus Alex's inbox notices and the ActBlue duplicate check) and Alex's weeks (OPP-101 with its reason, follow-up, completion thanked, plan adjusted to 15 min after AX-08 with OPP-203) against the live :8800 stack. It records each step as an audited operations artifact and restores a clean start. Verified: 31 PASS, 0 FAIL.
- **Agentic Alex journey** (`alex_agent.py`; the cockpit button **Run Alex's journey (agentic)**). The operations agent runs the whole journey with no per-step approval:
  - the first offer, OPP-101, with its reason
  - the follow-up at the agreed time
  - completion thanked with a next step
  - the plan adjusting to 15 min after AX-08, with OPP-203

  It escalates to a person only through the chief_of_staff, on two triggers: a **FRAUD ALERT** (duplicate or mismatched gift or signup, or an anomaly; here, Alex's Dec 1 receipt AB44484415 listed twice) and a **FINAL APPROVAL** summary before the run is finalized. Both appear under "Needs a person" with Approve and Reject buttons. Messages are queued only through POST /outbox (recorded_not_sent). Every step and decision is audited, and the run restores a clean clock at the end.
- Not yet: figures are stored as specs in `artifact.meta.spec` but are not drawn as charts in this page yet.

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
