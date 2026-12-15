# Tasks

One section per part. Pick one, put your name as owner, and stay inside its files. Everything uses the pack's synthetic data; Python 3.9+ standard library only; never read an `answer-keys/` folder. Where a part's README has a "Not done" or "Not built" section, that section is its list of open gaps.

## Launcher and demo console

- Owner:
- Files owned: `run_demo.py`, `shell/server.py`, `shell/index.html`, `DEMO.md`.
- Contract: in: `--mock-port` (default 8787), `--reset`. Out: one mock API and each app on its own port, the console first (ports: `PORTS` in `run_demo.py`); the console reads `GET /clock` and moves it only with `POST /clock/advance {"to": <step time>}`; `POST /api/go {"step": id}` answers 409 for a passed step; `POST /api/restart` restarts the mock and empties the gift notice. The Alex companion gets `SHELL_OWNS_CLOCK=1`.
- Open: restart does not clear the intake store (`prototypes/intake/data/store.json`); the gift notice's mock address field defaults to 8787 whatever `--mock-port` says; no automated test for the console.
- Done when: `python run_demo.py --mock-port 8897` answers 200 on every port, every step of `DEMO.md` plays in order, a passed step answers 409, and Ctrl-C leaves no port open.
- Not to touch: the prototypes' own files, `mock-api/`.

## Shared counts (`core/counts.py`)

- Owner:
- Files owned: `core/counts.py`, `core/test_counts.py`.
- Contract: in: `counts.report(counts.Source(REPO / "data"), date)`. Out: a dict with `activation`, `stuck`, `exceptions` and `people`, each with its definition; one number per fact for the board and the digest, matching `GET /org/activation` and `GET /org/onboarding/status`.
- Done when: `python core/test_counts.py` passes, and the board and the digest show the same number for each shared fact on 2026-11-15 and 2026-12-13.
- Not to touch: the apps' rendering; the mock API.

## Intake: safety gate, redaction, local store

- Owner:
- Files owned: `prototypes/intake/` (`app.py`, `page.html`, `test_intake.py`, `README.md`).
- Contract: in: one typed signup (name, fake email, free text, availability, language, consent tick) and the mock URL (`--mock`, `--port`). Out, in order: the safety gate (a possible crisis goes to a person with the crisis resources in `RESOURCES` (`prototypes/intake/app.py`), no draft, no model call), the redacted text a model would see, consent, a matched task with its reason, a draft from QWELL with an opt-out line; approval writes `POST /outbox` and `data/store.json`.
- Open: the Claude path is tested only with a stand-in (no key); no way to empty the store from the page.
- Done when: `python prototypes/intake/test_intake.py` passes, and `DEMO.md` step 6 plays: the worrying preset stops at the safety gate, the Spanish preset is recorded `recorded_not_sent`.
- Not to touch: the board's `redact()` and `match_opps()` (import them, do not copy them).

## Gift notice

- Owner:
- Files owned: `prototypes/gift-notice/`.
- Contract: in: a pasted notice text, or `GET /test-inbox` from a local mock. Out: an editable gift row, one thank-you draft, CSV export; a duplicate by reference or by date, donor and amount is flagged and not added.
- Open: "Not built" in `prototypes/gift-notice/README.md`.
- Done when: `python prototypes/gift-notice/test_gift_notice.py` passes, and `DEMO.md` step 1 plays.
- Not to touch: `data/fundraising/`.

## Next-step board

- Owner:
- Files owned: `prototypes/next-step-board/`.
- Contract: in: the mock URL (`--mock`) and its clock. Out: `GET /api/board` with one row per person (status, stuck reason, next step, matched task, draft); `POST /api/approve` records `/org/assignments` and `/outbox`.
- Open: the same task is offered to many people (the data does not say whether one opening takes one volunteer or many); `SU-0023`'s pause ending in January is not handled; no CSV export of the board.
- Done when: `python prototypes/next-step-board/test_board.py` passes, and `DEMO.md` step 7 plays.
- Not to touch: `core/counts.py` definitions (change them in the shared-counts task).

## Alex companion

- Owner:
- Files owned: `prototypes/alex-companion/`.
- Contract: in: the mock URL (`--api`), its clock, and `SHELL_OWNS_CLOCK=1` from the launcher (no reset, no backward jump). Out: what Alex said, the plan, follow-ups and at most one draft per moment; approval writes `/outbox` and, for an offer, `/org/assignments`.
- Open: "Not done" in `prototypes/alex-companion/README.md`.
- Done when: `python prototypes/alex-companion/test_alex.py` passes, and `DEMO.md` steps 2 to 5 play.
- Not to touch: the mock's clock rules.

## Monday digest

- Owner:
- Files owned: `prototypes/monday-digest/`.
- Contract: in: `--as-of`, `--api`, `--serve`, `--port`. Out: the digest (counts, "Needs a person", recurring stuck points, measures) as Markdown and HTML; `--verify` prints PASS or FAIL per check and exits 1 on a mismatch.
- Open: "Not built" in `prototypes/monday-digest/README.md`.
- Done when: `cd prototypes/monday-digest && python -m unittest test_digest` passes, `--verify` prints "Counts match API", `--tamper active` exits 1, and `DEMO.md` step 8 plays.
- Not to touch: `core/counts.py` definitions.

## Unified app ("Next Step")

- Owner: devSebb
- Files owned: `app/`, `run_app.py`, `DESIGN.md`.
- Contract: one server and one page that replace the demo console and the separate pages. Screens: Today (the board as cards), Person (one person's timeline and draft), Monday (the digest), Add signup (intake), Gifts (gift notice). It imports the prototypes' rules and does not copy them. In: the mock URL. Out: the same records in `/org/assignments` and `/outbox`; nothing is sent.
- Open: being built. The screen spec is `DESIGN.md`; it keeps the look in `design-system/`.
- Done when: `python run_app.py` starts the mock and one app on one port, every screen works from that page, and its tests pass.
- Not to touch: the prototypes' rules (import them); `design-system/`.

## Security and privacy fixes

- Owner: devSebb
- Files owned: `core/safety.py`, `core/contact.py`, `core/guard.py` and their tests.
- Contract: one crisis check, one do-not-contact check and one request guard, used by every prototype. This task also edits each prototype's `app.py`, its page, its tests, `mock-api/server.py`, `shell/server.py` and section 9 of `SUBMISSION.md`.
- Open: in progress. Pull before you edit those files, and push small commits, so the changes do not collide.
- Done when: every test command in this file passes, plus `python -m unittest core.test_safety core.test_contact core.test_guard`.
- Not to touch: `redact()`, `data/`.

## Demo script and SUBMISSION TODOs

- Owner:
- Files owned: `SUBMISSION.md`, `README.md`; `DEMO.md` together with the launcher owner.
- Contract: in: the team's names and handles, a rehearsal of `DEMO.md`. Out: `SUBMISSION.md` with no TODO left.
- Open in `SUBMISSION.md`: every line `grep -n TODO SUBMISSION.md` prints, and the screenshots or video line.
- Done when: `grep -n TODO SUBMISSION.md` prints nothing, and one full rehearsal of `DEMO.md` runs from **Restart rehearsal** to step 8.
- Not to touch: code.
