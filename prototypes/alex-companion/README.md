# Alex companion (track 1, PROTOTYPE-ALEX-COMPANION)

A page that plays Alex Reyes's weeks on the mock GREATER API's scenario clock and, at each moment, shows what Alex has said, Alex's current plan, the follow-ups it set, and at most one draft for a person to approve. Approved drafts go to the mock's `POST /outbox` as `recorded_not_sent`; nothing is sent. Everything is synthetic.

Python 3.9+ standard library only. Claude is optional and off by default.

## Run

```
python mock-api/server.py                      # mock API on :8787 (or --port 8903)
python prototypes/alex-companion/app.py        # page on http://127.0.0.1:8803
python prototypes/alex-companion/app.py --api http://127.0.0.1:8903   # another mock port; or MOCK_API=...
python prototypes/alex-companion/test_alex.py  # starts its own mock on a free port
```

## What it does at each moment

| Jump | Clock | What the companion proposes |
|---|---|---|
| Nov 2: signup | `start` | Welcome plus a first task from the open remote openings that match Alex's skills and fit 40 minutes a week (OPP-101, newsletter proofread, 30 min), with the reason it fits (editing, 30 of 40 minutes, any time before Nov 18, so weekday evenings work). Approval records `POST /org/assignments` and sets a check-in. |
| Next follow-up | Nov 9 | The check-in date set at the offer (the task's due date or 7 days after the offer, whichever is first) shows as `due check-in`, and the draft checks in. |
| Nov 18: first task done | `first_task_done` | Thanks with recognition from Alex's record (`TC-005`: 35 minutes, caught a wrong date) and a next step: an editing task within the plan, or, when none is open, a dated promise to write with the next one (a follow-up). |
| Nov 25: availability drop | `availability_drop` | Reads `AX-08` ("about 15 minutes a week"), changes the plan to 15, and offers only tasks of 15 minutes or less (OPP-203), saying why. |
| Dec 8: appeals paused | `appeals_paused` | Reads `AX-14`, shows `fundraising_appeals` paused and `program_updates` allowed, and writes one reply for both roles (donor and volunteer): pause confirmed, program updates continue, check-in on the open task. No fundraising draft. |
| Jan 7, noon | `2027-01-07T12:00` | Plan still 15 minutes. Nothing due, so no draft. |
| Jan 8 | `2027-01-08T09:00` | Reads `AX-19` (Jan 7, 8:15 pm: "15 minutes a week is about right") and keeps the plan at 15. No opening of 15 minutes or less is open, so it promises the next one instead of asking for more. |

A button earlier than the current clock time resets the clock and the outbox (`POST /clock/reset`, `POST /outbox/reset`), then advances. With `SHELL_OWNS_CLOCK=1` (set by the repo's `run_demo.py`, whose demo console owns the clock) the page hides earlier buttons and the reset button, and `jump` and `reset` refuse to move the clock back. The mock keeps assignments until it restarts; the companion reads its own offers from the outbox, so a repeat assignment (409 `already_assigned`) is treated as already recorded.

## Rules it follows

- Extraction is deterministic (regular expressions over message bodies from `GET /test-inbox`): minutes a week, when, skills, interests, task done and minutes taken, giving interest without an amount, pause and keep requests. The page shows the quote behind each fact and checks the plan's minutes against `GET /story/alex/profile`, and the gift total against the deduplicated platform notices.
- Contact wishes come from `GET /contact-preferences` per purpose; what Alex said is shown beside the record. A paused or opted-out purpose is refused by the app before the outbox is called. `no_record` purposes are not used.
- One draft per moment: every unanswered message, due check-in and due follow-up is merged into one message, whatever the role. The draft never asks for money.
- A message that mentions research or the survey (`AX-15`) is kept out: nothing from it is read into the record or shown. Possible crisis messages and requests about one's own records (`AX-20`) go to a person with no draft.
- Every draft says it is from QWELL and how to opt out; a person can edit it and must approve it; the app refuses an edit that drops either line.

## Demo script for judges (about 3 minutes)

1. Reset. Point at "What Alex has said" (signup quotes), the plan (40 minutes, weekday evenings, editing) and the draft's reason. Approve: the outbox shows `OB-0001 recorded_not_sent` and the follow-up list shows a check-in on Nov 9.
2. Click "Next follow-up": the check-in is due and drafted. Approve.
3. Nov 18: the thank-you names 35 minutes and the wrong date Alex caught. No editing task is open, so it promises one by Nov 25. Approve.
4. Nov 25: the plan drops to 15 minutes, sourced to `AX-08` and matching Alex's record; the offer is the 15-minute FAQ read, and the reason says why. Approve.
5. Dec 8: `fundraising_appeals` is paused and `program_updates` allowed; one message covers the donor and volunteer roles. Approve.
6. Jan 8: `AX-19` repeats 15 minutes; the plan holds and nothing bigger is asked for. Note that AX-15 shows as "Kept out" with no text.

## Cost

- Deterministic path (default): \$0, no model calls.
- Optional Claude path: with `ANTHROPIC_API_KEY` set and `anthropic` importable, a button sends the moment's Alex messages and draft, redacted (names, emails, phones, ZIP codes), to `claude-haiku-5-5` (\$0.10 per million input tokens, \$0.50 per million output tokens). It prints tokens and cost per call and shows the session total on the page. Claude's reading is shown beside the rules (rules win), and a polished draft is used only if its numbers are a subset of the original's and it keeps "QWELL" and the opt-out line.
- Estimate, unverified (no key was available when this was built): one click is about 600 input and 400 output tokens, about \$0.0003; 100 volunteers with 4 moments a month is about \$0.10 a month.

## Files

- `app.py`: the page and HTTP handlers.
- `companion.py`: mock API client, extraction rules, plan, follow-ups, matching, the one-draft composer, approval, optional Claude.
- `test_alex.py`: `unittest` tests; starts its own mock on a free port.

## Not done

- Only Alex. The same rules are not yet run over the other signups (`SU-0009`/`SU-0038`, `SU-0023`, `SU-0031` and so on).
- The Claude path is untested here (no API key).
- `AX-19` arrives at 8:15 pm on Jan 7, so the Jan 7 noon jump cannot read it; the Jan 8 jump does.
