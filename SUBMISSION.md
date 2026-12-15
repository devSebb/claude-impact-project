# Submission

The problem, the evidence and the solution are in [`README.md`](README.md). This file answers the organizers' template. Every number comes from the pack's synthetic data as of 2026-12-13 unless stated.

## 1. Team and track

- Team name: TODO (team to fill in)
- Team members: TODO (team to fill in)
- Track: Modern Organization Operations
- How far you got: the minimum demo (`prototypes/gift-notice`), and from the full brief: Alex's first task with a stated fit, the plan changing when Alex's time drops, a follow-up at the agreed time, completion recorded with thanks and a next step, Clayton's digest with counts that match `GET /org/activation`, per-purpose preferences for a volunteer who also donates, and time to first task as a measure. Leadership minutes per ten signups is reported as lead touches per ten people, because staff time was never timed.
- The QWELL user named in the brief: the General Operations Lead; Executive Director Clayton Gibson reads the digest.

**Summary.** Volunteers who sign up for QWELL stall at every step that needs a person: 65 of 84 have never contributed, while short remote tasks sat open. We built an agent that works out, for each person, why they are stuck and the one next step that fits what they told QWELL (time, skills, language, access, what they already did and what they asked for), drafts it in QWELL's voice for the operations lead to approve in batches, and hands the hard cases to a person. Clayton gets a Monday digest with checked counts, the exceptions that need him and the recurring stuck points with a process fix for each. The operations lead stops placing people by hand; Clayton sees where to step in.

## 2. The demo judges see by 8:00

- Starting point: `python run_demo.py` (one mock API, every prototype, the demo console on 127.0.0.1:8800), clock at 2026-11-02 09:00, moved forward by the console in story order (`DEMO.md`). Files: `data/org-ops/volunteer-journey/`, `data/story/`, `data/org-ops/volunteers.csv`, `data/shared/contact_preferences.csv`. Endpoints: `/org/signups`, `/org/activation`, `/org/opportunities`, `/org/onboarding/status`, `/org/assignments`, `/clock`, `/story/alex`, `/test-inbox`, `/contact-preferences`, `/outbox`.
- Steps in the demo:
  1. **Gift notice** (`prototypes/gift-notice`): paste `Dec 10, 2026. Juniper Circle gave $250 for volunteer training. Gift reference DEMO-017.`, approve, export CSV; paste it again: flagged, total still \$250, one thank-you.
  2. **Alex's weeks** (`prototypes/alex-companion`): Nov 2 first offer (OPP-101, 30 of Alex's 40 minutes, editing) with a follow-up set; Nov 18 thanks citing the proofread that caught a wrong date; Nov 25 Alex's email cuts time to 15 minutes and the next offer is 15 minutes; Dec 8 fundraising paused, program updates continue, one message for Alex as donor and volunteer; Jan 8 Alex repeats 15 minutes and the plan holds.
  3. **The board** (`prototypes/next-step-board`): 83 rows; show the hand-offs, the quiet rows, the merged duplicate, the Spanish draft; approve a batch, and see it recorded in `/org/assignments` and `/outbox`.
  4. **Clayton's digest** (`prototypes/monday-digest`): counts with "Counts match API (16 checks passed)", 29 exceptions, recurring stuck points to approve or decline; then `--verify --tamper active` shows the check failing on a wrong number.
- The four things QWELL asks to see:
  - A routine case without the Executive Director: the board's 47 task offers and 13 check-ins go to the operations lead, not Clayton.
  - A replay that remembers: the duplicate signup (`SU-0009` = `SU-0038`) is merged with one apology; Alex's January email keeps the 15-minute plan from November; Alex's Dec 8 pause holds for every later draft; a repeat gift notice is refused.
  - A short update for the director: the Monday digest.
  - Research kept apart: Alex's survey mention (`AX-15`) shows only as "kept out"; nothing reads it into Alex's record.
- Planted cases handled (each has a test): Alex's time drop (`AX-08`) and its January repeat (`AX-19`); Alex's fundraising pause (`AX-14`); the duplicate signup `SU-0009`/`SU-0038`; the paused `SU-0023`; `SU-0024` asked for no donation emails; the business owner `SU-0044` (to the CRO); the access request `SU-0031` (to a person, fitting remote tasks listed); the Spanish signup `SU-0047`; the remote-only `SU-0042`; the six unanswered signups; `SU-0022` and `SU-0043` placed without follow-up; `SU-0045`'s missed invite; agreements unsigned 12 days or more; the duplicate gift notice; Alex's repeated `DEMO-AX-1201` gift in the ActBlue-style export.
- Scorer output: Track 1 has no scorer. `python prototypes/monday-digest/digest.py --api <mock URL> --as-of 2026-12-13 --verify` prints PASS for each count against `GET /org/activation`.
- What is simulated: sending (the mock outbox records drafts as `recorded_not_sent`), time (the scenario clock), and all data.

## 3. How another volunteer runs it

- What they need: Python 3.9 or newer. No packages, accounts or API key. Optional: `pip install "anthropic>=2"` and `ANTHROPIC_API_KEY` for Claude-polished drafts.
- Setup from a fresh clone:
  ```bash
  git clone https://github.com/devSebb/claude-impact-project && cd claude-impact-project
  python run_demo.py                        # open http://127.0.0.1:8800
  ```
  The other prototypes' commands are in [`README.md`](README.md#run-it).
- Where settings live: each prototype's main file (`app.py`; `companion.py` for Alex; `digest.py` for the digest) holds its model name (`MODEL`) and draft templates; command-line options set the mock URL, port and clock. A volunteer may change templates, ports and the clock; the consent and hand-off rules should change only with the owner's approval.
- Setup scope: one clone, no install, two commands.
- Test cases: `python prototypes/gift-notice/test_gift_notice.py`, `python prototypes/next-step-board/test_board.py`, `python prototypes/alex-companion/test_alex.py`, `python prototypes/intake/test_intake.py`, `python core/test_counts.py`, and `cd prototypes/monday-digest && python -m unittest test_digest`. Each passing run ends with `OK`.
- **Optional: the role-enforced database layer (gestalt Postgres).** `db/setup.sh` stands up the same `gestalt` DB used on the build VM, or upgrades it in place without dropping anything. It needs local PostgreSQL 14+, sudo and `pip install psycopg2-binary`. Run `bash db/setup.sh`; it ends with an RLS self-check and `SETUP OK`. Four roles log in as themselves:
  - `chief_of_staff` plans, and is the only role that can delegate
  - `finance` and `operations` write only their own rows
  - `redteam` reads everything and writes findings only

  Every write lands in an append-only `audit_log`. The backend that uses it, with its run steps and what is not built yet, is described in [`prototypes/ops-cockpit/README.md`](prototypes/ops-cockpit/README.md). The demo above does not need it.
- **How to pause it:** stop the app's process (Ctrl-C). Nothing runs on a schedule and nothing is sent without a person pressing approve, so stopping the app stops every agent action. Unapproved drafts are rebuilt from the data the next time it starts; approved ones are already in the outbox and assignments, and the board does not offer the same task to the same person twice (`/org/assignments` refuses repeats with 409).

## 4. What it costs after the free credits

- Example monthly volume: 40 signups, 4 weekly board runs, 4 digests, 160 personal moments (Alex-style follow-ups), 60 gift notices.
- Model: `claude-haiku-5-5`, optional, only to polish drafts and the digest summary. The rules, matching, counts and templates need no model; Haiku is the cheapest model and the task is rewording a short draft.
- Tokens and cost per run, **measured** with the real API on Dec 14, 2026 (Haiku thinks before it answers, so output tokens run higher than the reply's length):
  - one new signup (safety flag + draft, 2 calls): 597 input, 793 output tokens, \$0.0005
  - the whole board (69 drafts): 26,981 input, 55,277 output tokens, \$0.030
  - one Alex moment (2 reads + 1 draft): \$0.0016
  - digest summary and gift thank-you: not measured; estimates of about 400/100 and 300/150 tokens, about \$0.0001 each
- AI cost per month, from the measured runs: board 4 × \$0.030, moments 160 × \$0.0016, new signups 60 × \$0.0005, digests 4 × \$0.0001, gifts 60 × \$0.0001: **about \$0.42 a month** at \$0.10 per million input and \$0.50 per million output tokens. The volumes (60 signups and 160 moments a month) are assumptions; 60 signups matches the pack's 84 signups over six weeks.
- Hosting and software per month: \$0. It runs on a laptop with Python's standard library.
- Volunteer work per month to run and review it: reading and approving the board's drafts each week (47 offers and 13 check-ins on Dec 13; fewer once the backlog clears), reading one digest a week, and reviewing hand-offs.
- What still works if the AI budget is zero: everything. The template path is the default.

## 5. Decisions that stay with a person

- Sending any message / the operations lead / a draft per person with the task, why it fits, thanks from their own record, the contact purpose, and the consent source.
- Someone who may be in crisis / a person on the team right away / the message flagged with the crisis resources (988, The Trevor Project, Trans Lifeline, 911), no draft.
- A business offering a partnership (`SU-0044`) / the CRO / the signup routed with the business named, no volunteer draft.
- An access request (`SU-0031`) / the operations lead / the request with the remote tasks that fit today listed.
- A complaint or anything the agent isn't sure about / the operations lead / the case listed as a hand-off with its reason.
- A process change from a recurring stuck point / Clayton / the count, the people affected and the proposed fix, with approve or decline.
- Alex's request for a 2026 gift summary (`AX-20`) / finance / the request handed off, no draft.
- When someone who paused may be asked again / the operations lead / the pause date; the agent stays quiet until then.

## 6. Owner and backup

- Proposed owner at QWELL: the General Operations Lead.
- Backup: the Executive Director.
- Who on the team answers questions in January: TODO (team to fill in GitHub handles).
- Weekly: start the board, approve or edit the drafts, handle hand-offs, run the Monday digest.

## 7. Portable export

- Format: CSV (gifts), Markdown and HTML (digest), JSON (board at `/api/board`).
- Contents: gifts with date, donor label, amount, stated purpose, reference and thank-you; for each person, status, stuck reason, next step, matched task and draft; the digest's counts, exceptions and stuck points.
- Command or button: "Export CSV" in the gift notice; `python prototypes/monday-digest/digest.py --as-of <date>`; `curl http://127.0.0.1:8802/api/board`.
- Loading elsewhere: CSV and Markdown open in any spreadsheet or doc tool; the board JSON converts to CSV with one script. A CSV export for the board is not built yet.
- Anything locked in a paid service: nothing.

## 8. The January measure

- Measure: share of signups completing a first task within 7 days; repeat contributions; signups with no task offered; lead touches per ten people.
- How it's collected: the digest computes all four from the same records the board reads, every Monday.
- Baseline (Dec 13, from the pack's data): 5 of 77 within 7 days (6.5%); 9 of 16 people with a first task contributed more than once in 90 days; 34 contacted signups never offered a task; 16.5 lead touches per ten people. Staff time per signup (25 minutes) and 150 leadership minutes per ten signups are planning estimates, unverified.
- Success after four weeks: TODO (QWELL to set); a proposal is every new signup offered a fitting task within 7 days.

## 9. Data and privacy

- Pack files and endpoints: listed in section 2.
- Sent to Claude, only on the optional path: the draft text with the first name replaced by a placeholder, after local redaction of names, emails, phones and ZIP codes; for the digest, computed numbers only. Signup free text, contact details, IDs and `member_ref` stay on the machine. A test checks redaction over all 70 signups.
- Contact preferences: `GET /contact-preferences` per purpose when it knows the person; otherwise the purposes ticked on the signup form and the signup's status. The mock outbox only warns for signup-only people, so the agent decides consent itself and makes no draft without it. Pausing fundraising appeals does not stop program updates (Alex, Dec 8).
- Research kept apart: no survey data is read; Alex's survey mention is excluded from their record.
- Answer keys: none read, none in a prompt, none in this repo.
- Before real data: a review of the redaction step on real signups, the consent source of truth, and whether one opening can take more than one volunteer.

## 10. Repo

- Repo URL: https://github.com/devSebb/claude-impact-project
- MIT License in the repo's root: yes
- Commit or tag to judge: the latest commit on `main`; all six test suites last passed at `b24694d`.
- Screenshots or a short video: none yet
