# Every helper gets a next step

QWELL × Claude Code Impact Lab, Austin, 2026-12-14. Track 1: Modern Organization Operations. All data is the starter pack's synthetic data; nothing is sent to anyone.

## The problem

The numbers in this section and the next are an analysis of the 2026-12-13 snapshot of `data/org-ops/volunteer-journey/` (`onboarding_status.csv`, `activation_status.csv`), recorded at the event and not updated. The Monday digest recomputes the current ones: `prototypes/monday-digest/digest-2026-12-13.md`.

People offer to help QWELL and then hear nothing, or get a task that doesn't fit them. In the pack's data, as of December 13, **65 of the 84 people** in the volunteer pipeline have never contributed. Nobody owns volunteer placement full-time, so each step that needs a person waits until someone has time.

Where people stop (`data/org-ops/volunteer-journey/onboarding_status.csv`, 82 people):

| Step | People who reach it | Median days from the step before (max) | Who does it |
|---|---:|---|---|
| Signed up | 82 | | |
| Got a reply | 68 | 3 (18) | a person |
| Agreement sent | 67 | **0** (0) | automatic |
| Agreement signed | 48 | 1.5 (6) | the volunteer |
| Workspace invite | 47 | **0** (0) | automatic |
| First task offered | 33 | 4 (28) | a person |
| First task done | 16 | 2 (14) | the volunteer |
| Check-in after the task | 11 | 3 (4) | a person |

The two automatic steps happen the same day, every time. Every step that waits on a QWELL person stalls or is skipped. That is the root cause.

## What the data shows

1. **Tasks exist, but nobody offers them.** 16 people signed the agreement and were never offered a task, some for 80 to 90 days. Each had 1 to 17 open remote tasks of 30 minutes or less available within 7 days of signing. 34 signups marked "contacted" have never been offered one.
2. **Agreements go unsigned.** 19 of 67 agreements were never signed, and a task almost never comes before signing. QWELL's own onboarding plan calls for one reminder after 5 days; the data shows none.
3. **Offers are not followed up.** 17 of 33 offered tasks were never done; 15 have waited more than 7 days, and nobody checks in until a task is done.
4. **Signups go unanswered.** 14 never got a reply; 13 more waited more than 7 days.
5. **No reason to return.** 16 people did a first task, 9 came back, 5 never got a check-in.

Only 5 of 77 people did a first task within 7 days of signing up (6.5%), the brief's January measure.

What the data cannot show: why people stall, or what would change it. The pack's generator draws these drop-offs at random (`tools/ext/gen_volunteer_journey.py` in the starter pack), so patterns such as "a faster reply leads to more contributions" are how the data was built, not evidence about people. Only QWELL's real records in January can show whether a fix works.

## The solution

An agent that does the steps a person never gets to, drafts every message for a person to approve, and shows the director where he is needed. It follows QWELL's own onboarding plan (`data/org-ops/volunteer-journey/onboarding_steps.json`, from the December 7 call), which already says what each step should automate and what needs a person.

For each person it finds:

- **Why they are stuck**: the first onboarding step not done and how long they have waited, plus checks the data lacks: a task longer than the time they offered, an in-person offer to someone who can only work remotely, a reply in a different language from the signup, an access need with no fitting offer, a business in the volunteer queue, the same person signed up twice.
- **The one next step**: offer a task, check in, thank them and offer the next task, hand them to a person, or stay quiet.
- **A draft** in QWELL's voice: why the task fits, thanks for what they actually did, from QWELL, with an opt-out line.

Across people it counts **recurring stuck points**, each with the process change that would stop it, for the director to approve or decline. Fixing the step once beats chasing people one by one.

People stay in charge. Nothing is sent: approved drafts are recorded in the mock outbox. A crisis, a complaint, a business partnership or an access request goes to a person with no draft. Anyone who paused or did not agree to volunteer asks gets nothing. Volunteers are never ranked or labelled.

## The prototypes

| Prototype | Who uses it | What it does |
|---|---|---|
| [`prototypes/gift-notice`](prototypes/gift-notice/README.md) | a volunteer | The track's minimum demo: paste a gift notice, get an editable row and a thank-you, export CSV; a second paste is flagged as a duplicate |
| [`prototypes/next-step-board`](prototypes/next-step-board/README.md) | the operations lead | One row per person: why they are stuck, the next step, the task that fits and why, the draft; approve in batches; recurring stuck points |
| [`prototypes/alex-companion`](prototypes/alex-companion/README.md) | the operations lead | Plays Alex Reyes's weeks on the scenario clock: first offer, thanks, time drops to 15 minutes, fundraising paused while program updates continue |
| [`prototypes/intake`](prototypes/intake/README.md) | the operations lead, live on stage | A new signup typed in: safety check first, the redacted text a model would see, the task that fits, a QWELL draft, approval into the outbox |
| [`prototypes/monday-digest`](prototypes/monday-digest/README.md) | Executive Director Clayton Gibson | Counts checked against the API, the exceptions that need a person, recurring stuck points with fixes, the January measures |

The duplicate signup is merged into one row. For the counts per next step on December 13, run `python prototypes/next-step-board/app.py --clock 2026-12-13T18:00:00-06:00 --cli`.

## Run it

With Python 3.9 or newer, run `./run_demo.sh` from this branch. No packages or API key required. Open [gift notice](http://127.0.0.1:8801), [next-step board](http://127.0.0.1:8802), [Alex companion](http://127.0.0.1:8803) or [Monday digest](http://127.0.0.1:8804). Ctrl-C stops all six services. Restarting rebuilds the synthetic stores and resets the mock.

The board and Alex share a clock. The [submission](SUBMISSION.md) includes a December 13 walkthrough. Use the [JSON API guide](docs/API.md) to build another UI with pseudonymous references. The launcher prints the data API URL (normally port 8788). Set `QWELL_DATA_API` to that URL for any separate CLI process.

For the full demo console and the typed intake prototype, stop the shell launcher first, then use the console launcher below.

```bash
python run_demo.py          # one mock API, every prototype, and the demo console on http://127.0.0.1:8800
python run_demo.py --reset  # from a second terminal: start a rehearsal over
```

The console owns the scenario clock and runs the story in clock order; the click-by-click script is [`DEMO.md`](DEMO.md). The board and the digest take their counts from one module, `core/counts.py`. Each prototype's test file starts its own mock on a free port. Work still open, split by owner, is in [`TASKS.md`](TASKS.md).

## What's in this repo

- `prototypes/`: the prototypes; `core/`: the shared counts; `shell/` and `run_demo.py`: the demo console and launcher.
- `app/` and `tests/` contain intake, the vault, the data API and its checks.
- `data/` and `mock-api/`: copied from the [starter pack](https://github.com/greaterqwell/claudeimpactlabATX) so a fresh clone runs. The pack's answer-key folders are left out.
- `LICENSE`: MIT.

## Known gaps

- The Claude path (`claude-haiku-5-5`, redacted input) is optional. It ran with the real API on Dec 14, 2026; measured costs are in `SUBMISSION.md` section 4.
- The board offers the same task to many people. The data doesn't say whether one opening takes one volunteer or many.
- The gift notice's thank-you doesn't check contact preferences.
- Open question for QWELL: can a short remote task come before the volunteer agreement is signed? If yes, the unsigned agreements stop blocking first tasks.

## Contributing

Everyone works on `main` and pushes to it directly: pull before you start, pull again before you push, and never force-push. There are no other branches and no pull requests. The full rules are in [AGENTS.md](AGENTS.md), written so that AI agents follow them too.
