# Volunteer engagement: the idea and four prototypes

Intents and constraints: `intent.md`. Use cases and scenarios: `spec.md`. All data is the pack's synthetic data.

## The idea in one paragraph

QWELL loses volunteers in the gap between "I'd like to help" and a first task: 65 of the 84 people in the pipeline have never contributed, and 14 signups never got a reply (`activation_status.csv`, `onboarding_status.csv`, as of 2026-12-13). The agent reads each person's journey, works out the one next step that fits what that person said (their skills, time, language, access needs, what they already did and what they asked for), drafts it in QWELL's voice for a person to approve, and tells Clayton where he is needed. Across people it counts where journeys get stuck, so QWELL can fix the process step instead of chasing people one by one.

## Failure modes or something simpler?

Simpler. The pack already records each person's first missing onboarding step (`onboarding_status.csv` `stuck_at` and `stuck_for_days`), so a full error-analysis cycle (write notes on each journey, group them into modes, label) would rebuild a column that exists. What stays from the idea:

- **Stuck reason** per person: the `stuck_at` step and days waited, plus six mismatch checks the column lacks (offered time over stated time; in-person offer to remote-only; reply language differs from signup language; access need with no fitting offer; a business in the volunteer queue; the same person signed up twice).
- **Next step** per person: one of offer a task, check in, thank and propose the next task, hand to a person, or stay quiet.
- **Recurring stuck points**: a count per stuck reason with the process fix beside it (for example "agreement never sent: 20 people; fix: send it with the welcome reply"). This is the failure-mode view, reduced to a table.

## The four prototypes

Each lives in its own folder under `prototypes/`, runs on Python 3.9+ with the standard library only, and talks to its own mock API on its own port. Claude is optional: with `ANTHROPIC_API_KEY` set, drafts come from `claude-haiku-5-5` after local redaction, and the run prints tokens and cost; without a key, drafts come from templates in QWELL's voice. No key is set on this machine today.

### PROTOTYPE-GIFT-NOTICE (the track's required minimum demo)

- A page where a volunteer pastes a gift notice. Date, donor label, amount, stated purpose and reference fill an editable row, with the notice shown beside it.
- Approve: the row is saved and exported to CSV with a short, editable thank-you that keeps the stated purpose.
- Paste the same notice again: flagged as a duplicate (same reference, or same date, donor and amount), not added; the export still totals \$250 and there is one thank-you draft.
- Test notice: `Dec 10, 2026. Juniper Circle gave $250 for volunteer training. Gift reference DEMO-017.`
- serves: INTENT-GIFT-RECORDED-ONCE

### PROTOTYPE-NEXT-STEP-BOARD (the core of the idea)

- One row per person in the pipeline as of the clock date: status, stuck reason, days waiting, the next step, and for a task offer the opportunity that fits with a one-line reason ("remote, 20 minutes, uses your Spanish").
- Matching: open opportunities from `/org/opportunities` filtered by stated minutes, remote need, skills words and language.
- Hand-offs, with no draft: `SU-0044` (business, to the CRO), `SU-0031` (access request, to a person, with fitting remote tasks listed), anyone uncertain.
- Stay quiet: paused or withdrawn people (`SU-0023`), and anyone without consent for volunteer asks. Consent comes from `/contact-preferences` when it knows the person, otherwise from the signup's ticked purposes and status, because the mock outbox only warns for signup-only people.
- Duplicates (`SU-0009` and `SU-0038`) become one row and one draft that apologizes for the wait.
- The operations lead edits and approves selected rows together; each approval records `POST /org/assignments` and `POST /outbox`.
- serves: INTENT-EVERY-HELPER-ENGAGED, INTENT-ASK-FITS-PERSON

### PROTOTYPE-ALEX-COMPANION (the judges' walk-through)

- A page that plays Alex's weeks on the scenario clock with jump buttons (`start`, `first_task_done`, `availability_drop`, `appeals_paused`, then January).
- At each step it shows what Alex has said so far, Alex's current plan (minutes a week, skills, contact wishes by purpose), and the drafts it proposes.
- Nov 2: first task offer with the reason it fits (editing, 40 minutes, weekday evenings). Nov 18: thanks with recognition from Alex's record ("caught a wrong date"). Nov 25: `AX-08` cuts time to 15 minutes, so the next offer is 15 minutes or less. Dec 8: `AX-14` pauses fundraising, so no fundraising draft goes out and program updates continue. Jan 7: `AX-19` repeats 15 minutes, and the plan holds.
- A follow-up date is set when a task is offered and appears as a due check-in.
- Alex is a donor and a volunteer: one message per moment, never one per role.
- serves: INTENT-ASK-FITS-PERSON

### PROTOTYPE-MONDAY-DIGEST (Clayton's view)

- One short page and a markdown file for a chosen Monday: active, inactive and never-activated counts with the change from the week before, each checked against `GET /org/activation` for the same date, with the check's result shown.
- Exceptions that need a person: signups with no reply for more than 7 days, placed people with no follow-up (`SU-0022`, `SU-0043`), a missed workspace invite (`SU-0045`), agreements unsigned for 12 days or more, hand-offs.
- Recurring stuck points: count per stuck reason with its process fix, for Clayton to approve or decline.
- Measures: median days to first task, the share of people with a first task within 7 days, and lead touches per 10 signups from `onboarding_status.csv` `lead_touches`.
- Format follows `data/org-ops/volunteer-journey/examples/weekly-digest-sample.md`.
- serves: INTENT-DIRECTOR-SEES-EXCEPTIONS, INTENT-FIX-RECURRING-FAILURES

## How they fit together for the demo

Gift notice first (the floor), then Alex's weeks (what judges check), then the board (what the operations lead uses on Monday), then the digest (what Clayton reads). The board and the digest share the stuck-reason rules; each prototype holds its own copy today, and one copy can be pulled out after 8:00 if they are merged.

## Not in these prototypes

The 140-person roster, points or rewards, real sending, any live QWELL system, any `answer-keys/` file.
