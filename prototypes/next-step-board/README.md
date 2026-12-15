# Next-step board (PROTOTYPE-NEXT-STEP-BOARD)

One row per person in QWELL's volunteer pipeline, as of the mock API's scenario clock. Each row shows the person's activation status, why they are stuck, the one next step that fits them, and, for a task offer, the open opportunity that fits with a one-line reason. The operations lead edits the drafts, selects rows and approves them together. A second table counts how often each stuck reason recurs, with the process fix that would stop it.

All data is the pack's synthetic data. Nothing is sent: approving records an offer with `POST /org/assignments` and the message with `POST /outbox` (purpose `volunteer_asks`) on the mock, which delivers nothing.

## Run

Python 3.9 or newer, standard library only. From the repo root:

```bash
python mock-api/server.py --port 8902                                   # leave running
python prototypes/next-step-board/app.py --clock 2026-12-13T18:00:00-06:00 --cli   # move the clock, print the table
python prototypes/next-step-board/app.py                                # page on http://127.0.0.1:8802
python prototypes/next-step-board/test_board.py                         # starts its own mocks on free ports
```

Options and their defaults: `python prototypes/next-step-board/app.py --help` (`MOCK_API` also sets the mock URL). `--clock` only moves the mock clock forward, so restart the mock to start over.

## What each row decides

- **Stuck reason**: the first missing onboarding step and days waiting (`GET /org/onboarding/status`; the agreement step is split into "never sent" and "unsigned"), plus six checks the column lacks: offered time over stated time, in-person offer to a remote-only person, reply language differs from signup language, access need with no fitting offer, a business in the volunteer queue, and the same person signed up twice (same lower-cased email or phone).
- **Next step**, checked in this order:
  1. Withdrawn or paused: stay quiet.
  2. Words that suggest a crisis: hand to a person now, with the crisis resources from `GUARDRAILS.md`. No draft.
  3. A business ("Partner my business"): hand to the CRO. No draft.
  4. An access request: hand to the General Operations Lead with the fitting remote tasks listed. No draft.
  5. No consent for volunteer asks: stay quiet. Consent comes from `GET /contact-preferences` when it knows the email (paused, opted out or do-not-contact blocks), otherwise from the signup's `ok_to_contact_for` and status. The mock outbox only warns (`no_consent_on_record`) for signup-only people, so the board never relies on it: no consent found here means no draft and no POST.
  6. An open offer: under 7 days old, stay quiet until the check-in date; older, check in. An offer that doesn't fit (too long, or in person for someone remote-only) is replaced with a task that fits.
  7. Fully onboarded and contributed in the last 14 days: stay quiet this week.
  8. Has contributed: thank and next task. Otherwise: offer a first task.
  9. No open task fits: hand to a person.
- **Matching**: open opportunities not past due, filtered by stated minutes (parsed from the person's words; a later email such as Alex's `AX-08` "about 15 minutes a week" wins), remote need, weekday or weekend for in-person slots, and language (a Spanish signup gets only Spanish tasks); ranked by skill words, Spanish, programs the person asked about, and a short first task.
- **Recognition** quotes only the person's own `task_completions.csv` row. No points, no rankings.
- **Drafts** are templates in QWELL's voice (English or Spanish; email, or SMS for people who prefer text). Each says it is from QWELL and how to opt out. Approval refuses any edited draft that drops either, and refuses rows whose next step isn't a draft.

## Demo steps

1. Start the mock on the port `--mock` points to (see `--help`) and run the CLI line above. Point at the counts line: rows per next step, and the activation counts from `GET /org/activation`.
2. Open http://127.0.0.1:8802. Show `SU-0044` (to the CRO, no draft), `SU-0031` (to a person, fitting remote tasks listed), `SU-0023` (paused, quiet), `SU-0009 + SU-0038` (one row, one apology), `SU-0047` (Spanish draft, Spanish task), `SU-0042` (a 15-minute remote task replacing the in-person shift), `SU-ALEX` (15 minutes, from Alex's email).
3. Edit `SU-0042`'s draft, tick it and a few others, press **Approve selected**. Each row shows its assignment id and outbox id, and the board reloads: those people now wait for a reply.
4. Scroll to **Recurring stuck points**: the agreement step is split into "unsigned" and "never sent", and the two add up to the people stuck at the agreement; each line has its process fix.

## Claude (optional) and cost

With `ANTHROPIC_API_KEY` set and the `anthropic` package importable, each template draft is rewritten by `claude-haiku-5-5` and the run prints tokens and cost (\$0.10 per million input tokens, \$0.50 per million output). The model sees only the draft with the first name replaced by `{first_name}`, after `redact()` removes emails, phones, ZIPs and every known name. It never sees the signup's free text, `member_ref` or contact details. A rewrite that drops the placeholder, "QWELL" or the opt-out line is discarded and the template is kept.

Estimated cost of one full run: about 270 input and 160 output tokens per draft, times the draft count that `--cli` prints for the clock date. This is an estimate at 4 characters per token, unverified: no key was available when this was built. Without a key the template path runs at \$0 and is the default.

## Files

- `app.py`: board logic, CLI, web server and approve.
- `page.html`: the page.
- `test_board.py`: the rules above, redaction, and approve.
