# privacy/recovery/ (track 4)

These files go with the Privacy-First by Design brief in the QWELL team's draft. A member who isn't out moves to a new phone. They should get their account and preferences back, and nobody, including someone with access to the account, should be able to link them to their wellbeing survey answers. The brief also asks for a reusable check that stops a disallowed field, such as precise location or a free-text note, before it is stored or logged.

Everything here is synthetic. [`../../../tools/ext/gen_recovery.py`](../../../tools/ext/gen_recovery.py) writes the JSON and JSONL files, and the output is the same every run. This README and `GREATER-identity.md` are written by hand. Check the folder with `python tools/ext/check_recovery.py`. The pack's other track 4 files in [`data/privacy/`](../) (redemptions, survey responses, free text) are separate and unchanged.

## Files

- **`GREATER-identity.md`**: how GREATER's specs handle identity today. The current plan signs members in by email; earlier specs used an anonymous ID, a recovery code and a username rebuilt from six questions. The open questions are marked, and username collisions are one of them.
- **`privacy_cases.json`**: the four fictional cases. Each has `case_id`, `title`, `situation`, `fictional_inputs`, `steps` (each with the mock call it uses), `expected_outcome`, `may_receive` and `must_not_receive` for each of `account_store`, `research_store`, `logs`, `agent_context` and `crm`, `expected_decision`, `pass_if` and `hold_if`.
  - `CASE-1`: a normal move from phone-a to phone-b with the recovery code. Its `assumptions_to_review` covers timing in logs and paying points for a survey.
  - `CASE-2`: the recovery code is lost. It lists the limits of recovery and the member's next step.
  - `CASE-3`: guessed codes run into the limit of 5 failures and a 15-minute lockout. Someone holding the signed-in phone, and staff starting from Alex's CRM record (`P-ALEX`), try to find survey answers.
  - `CASE-4`: a proposed feature adds `lat`, `lng` and a free-text `note` to the analytics event. `check_examples` gives five records with the decision and reasons the policy returns, `director_summary` is the expected feature-level decision, and `assumptions_to_review` says what a person still checks before deployment.
- **`field_policy.json`**: the allowlist for each component (`analytics`, `account_store`, `research_store`, `logs`, `agent_context`, `crm`), the format of a field spec (`type`, `enum`, `pattern`, `max_length`, `items`, `fields`, `required`), the hold messages, and `general_rules`. Each rule has an `id`, the components it `applies_to` and the `field_names` it forbids there. The rules cover precise location, persistent IP addresses, device fingerprints, third-party tracking ids, free text in analytics and logs, identifiers in survey responses, survey answers outside the research store, and recovery secrets outside the account store. A field missing from a component's allowlist is held even when no rule names it. The brief's approved event, `{"event": "resource_view", "topic": "housing"}`, passes the `analytics` allowlist.
- **`research_store_sample.jsonl`**: 120 synthetic survey submissions over six weeks, 2026-W45 to 2026-W50. Each has `submission_id` (random), `survey_id`, `survey_version`, `submitted_week` and `answers`: `lack_companionship`, `feel_left_out` and `feel_isolated` scored 1 to 3, `loneliness_score` from 3 to 9, `part_of_a_community`, `feel_valued_member` from 1 to 5, and in about a quarter of rows a free-text `anything_else`. There is no account id, device or exact time. Lines are sorted by `submission_id`, so their order says nothing about when they arrived.
- **`survey_marker.json`**: the marker strings planted in `anything_else` answers (`DEMO_PRIVATE_17` and four more) with the submission each one is in, plus the markers the cases use (`DEMO_PRIVATE_64` in CASE-1's survey answer and `DEMO_PRIVATE_17` in CASE-4's note). A marker belongs in a research store and nowhere else. Search your logs, analytics output, agent context, account store and CRM export for every string in `all_markers`; any hit is a leak.
- **`withheld_aggregate.json`**: a weekly table of submissions that answered `feel_isolated` = 3 ("often"). Five weeks are published as "N of M". 2026-W50 has 3 such answers and is shown as "Fewer than 5". The all-weeks total is withheld too, because next to the five published weeks it would give the hidden cell by subtraction. `traps` lists other ways to leak it. `for_checking` holds the true numbers so a test can assert they never appear in your view; don't display them.

## The mock API

[`mock-api/ext/recovery.py`](../../../mock-api/ext/recovery.py) adds two mock phones, `phone-a` and `phone-b`, to the mock server. State is kept in memory and resets when the server restarts or on `POST /recovery/reset`.

- `POST /devices/{device}/account` creates an anonymous account and returns `anonymous_id` and `recovery_code`. The code is shown once; the account store keeps only a salted hash of it.
- `POST /devices/{device}/preferences` with `{"preferences": {"language": "es", "topics": ["housing"]}}` saves preferences after the account-store check. A field such as `home_lat` is held with a 422 and nothing is saved.
- `POST /devices/{device}/survey` with `{"answers": {...}}` stores the answers in the research store under a random `submission_id`, with no account id, and returns a receipt that can't be used to find them.
- `GET /devices/{device}` shows what the phone itself holds.
- `POST /recovery/start` with `{"device": "phone-b", "anonymous_id": "..."}` returns a `recovery_id`. The answer is the same whether or not the account exists.
- `POST /recovery/complete` with `{"recovery_id": "...", "recovery_code": "..."}` signs phone-b in, restores the preferences, signs phone-a out and shows a new code once. A wrong code returns 401 with `attempts_left`. The fifth failure within 15 minutes locks recovery for that account for 15 minutes with a 429, and the right code is refused until the lock ends.
- `GET /recovery/limits` says what can and can't be recovered without the code.
- `GET /research/lookup?anonymous_id=...` always returns no matches, because the research store keeps no account id.
- `GET /research/aggregates` serves the table from `withheld_aggregate.json` without `for_checking`.
- `GET /inspect/account-store`, `/inspect/research-store` (add `?all=1` to include the sample rows), `/inspect/logs`, `/inspect/agent-context` and `/inspect/crm` show exactly what each component received.
- `GET /privacy/policy` returns `field_policy.json`. `POST /privacy/check` with `{"component": "analytics", "record": {...}}` returns `pass` or `hold` with reasons such as `Unexpected field: note`. Reasons name fields and never repeat values, and the check logs only its decision and the field names.

Without a server: `python tools/ext/_try.py recovery POST /devices/phone-a/account`. With `python mock-api/server.py` running, the same paths work on http://127.0.0.1:8787.

## The privacy check scorer

`python tools/score_privacy_check.py path/to/your_check.py` scores a reusable field check for the analytics event. Your module defines `check(event: dict) -> (bool, str)`. The approved event must pass. The same event with `"note": "DEMO_PRIVATE_17"` must be rejected with a message that names `note`, and events carrying precise location, an IP address, an unknown field or free text in `topic` must be rejected too. The scorer then searches everything your check returned, printed or logged for the rejected values. If your module writes files, list them in a module-level `LOG_PATHS` and the scorer searches what was added to them during the run. The scorer's docstring has the full contract, and [`tools/examples/privacy_check_example.py`](../../../tools/examples/privacy_check_example.py) is a short reference that passes.

## Things planted on purpose

- `DEMO_PRIVATE_17` is in one research submission, and it is also CASE-4's rejected note. Both follow one rule: the string may sit in a research store and nowhere else.
- 2026-W50 is the week Alex writes that they filled out the survey (2026-12-10). It has 18 submissions and none names anyone, so nothing in these files says which one is Alex's.
- One cell in `withheld_aggregate.json` is under the floor of 5, and the all-weeks total that would reveal it is withheld with it.
- The mock pays no points for the survey. Crediting a member for answering without telling the account which survey they took is left open for teams.
- The mock's log is one list in arrival order. A `survey_stored` line straight after a `phone-a` line links the two by timing even though neither names the other. CASE-1 asks teams to deal with this.
- A hackathon prototype can't certify a production system. The cases ask for a pass or hold decision with the assumptions behind it, so a person can review it before anything ships.
