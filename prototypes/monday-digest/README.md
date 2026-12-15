# PROTOTYPE-MONDAY-DIGEST

One short Monday read for QWELL's Executive Director: who is active, inactive or never activated, what changed in the week, which people are stuck and need a person, which stuck points recur (with a process fix to approve or decline), and three measures. Track 1, Modern Organization Operations. Synthetic data only.

## What it does

- **Counts.** `digest.py` computes active, inactive, never activated, paused and withdrawn itself from `data/org-ops/` (signups, task completions, checked-in shifts), using the rule in `data/org-ops/volunteer-journey/README.md` ("Definitions"), for the chosen day and 7 days earlier. It then compares both against `GET /org/activation?as_of=<date>` and prints "Counts match API" or each difference.
- **Needs a person.** From `onboarding_status.csv`, recomputed as of the chosen day: signups with no reply for more than 7 days (same-email signups merged into one item), placed volunteers whose first task is undone for more than 7 days, a missed workspace invite, agreements unsigned for 12 days or more, and hand-offs (a business in the volunteer queue goes to the CRO; an access request gets a person plus remote tasks that fit). Each item shows the person ID, what is stuck, the days waited, the next action and an owner. No names, no ranking.
- **Recurring stuck points.** A count per `stuck_at` step (the agreement step split into "never sent" and "sent, not signed"), the median days waiting and a suggested process fix, each with approve / decline.
- **Measures.** Median days to first task, the share with a first task within 7 days of signup, lead touches per 10 people (`lead_touches` exists only in the December 13 snapshot). The `baseline.json` planning estimates are shown and labelled unverified.
- **Re-checks** (`--verify`): counts for the day and the week before against the API; each person's stuck step and days against `GET /org/onboarding/status`; for 2026-12-13 also against `activation_status.csv` and `baseline.json`; for 2026-11-15 against `examples/weekly-digest-sample.counts.json`. An unreachable API is a failure.

## Run

Python 3.9+, standard library only. From the repo root:

```
python mock-api/server.py --port 8904                       # terminal 1
cd prototypes/monday-digest
python digest.py --as-of 2026-12-13                         # writes digest-2026-12-13.md and .html
python digest.py --as-of 2026-12-13 --verify                # PASS/FAIL per check; exit 1 on any mismatch
python digest.py --serve                                    # http://127.0.0.1:8804/ with a date picker
python -m unittest test_digest -v                           # starts its own mock on a free port
```

`--api`, `--port` and `--out-dir` set the mock URL, the page port and the output folder; defaults are in `python digest.py --help`. The page also serves the markdown at `/digest.md?as_of=YYYY-MM-DD`; approve / decline choices are kept in the browser's localStorage.

## Demo steps

1. Start the mock on the port `--api` points to (see `--help`), then run `python digest.py --serve` and open the page on the `--port` it uses. The December 13 digest shows "Counts match API" with the number of checks passed.
2. Read the "Needs a person" tables (see `digest-2026-12-13.md`): signups with no reply, merged duplicates, placed people with no follow-up, missed invites, agreements unsigned 12+ days, and hand-offs to the CRO or to a person.
3. Pick November 15 in the date picker: the counts equal the pack's sample digest (`data/org-ops/volunteer-journey/examples/weekly-digest-sample.counts.json`).
4. Show the check catching a wrong number: `python digest.py --as-of 2026-12-13 --verify --tamper active` adds 1 to the active count and prints FAIL, exit code 1.

## Claude and cost

Optional. With `ANTHROPIC_API_KEY` set and the `anthropic` SDK installed, `digest.py` (file mode) asks `claude-haiku-5-5` for a 3-sentence summary. The model gets computed numbers only: counts, counts a week earlier, exception counts by kind, the top stuck point's label and count, the median days. No IDs, names or free text. Every number in the reply must appear in those facts (or be a week-over-week difference, a day of the month, or 7); otherwise the template summary is used and the note says which number failed. The run prints tokens and cost at \$0.10 per million input tokens and \$0.50 per million output tokens. With roughly 400 input and 100 output tokens (unverified; not run here, no key on this machine), one weekly run is about \$0.0001. Without a key, the template summary is the default and everything works; the page server always uses the template.

## Not built

- Last week's progress counts (new signups, replies, agreements signed) from the sample format.
- Spanish-reply, remote-only and time-mismatch checks (`SU-0047`, `SU-0042`, Alex): they belong to the next-step board; here SU-0047 shows only as an unsigned agreement.
- The Claude path is tested with a stub SDK only.
