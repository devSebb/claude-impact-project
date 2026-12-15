# Demo script

One click per line, in scenario-clock order. Everything runs from the demo console; the scenario clock only moves forward.

## Before the demo

```bash
python run_demo.py                    # mock API on 8787, console on http://127.0.0.1:8800
python run_demo.py --mock-port 8897   # if 8787 is busy
```

Open http://127.0.0.1:8800 and sign in with any username and password (the sign-in page is a mock: nothing is checked or stored). The console shows the mock's clock (Nov 2, 9:00 am) and the steps below. **Go** moves the clock to the step's time and shows the app beside the steps; a passed step is locked. To rehearse again, press **Restart rehearsal** (or run `python run_demo.py --reset` in a second terminal): the mock restarts at Nov 2 with an empty outbox and assignments, and the gift notice is emptied. Ctrl-C in the launcher's terminal stops everything.

If you started with `--mock-port`, set the gift notice's mock address field to that port before step 1's optional inbox load. The intake page keeps approved signups in `prototypes/intake/data/store.json` across rehearsals.

## The script

| # | Click | Say | Judges see |
|---|---|---|---|
| 1 | **Go** on "Gift notice"; **Use the test notice**, **Read the notice**, **Approve and save**; paste it again, **Read the notice**, **Approve and save** | "A volunteer turns a platform gift notice into a record and a thank-you. A repeat is caught." | The row (2026-12-10, Juniper Circle, 250.00, volunteer training, DEMO-017); the second paste flagged as a duplicate of G-0001; total stays \$250.00, one draft |
| 2 | **Go** on "Alex signs up, Nov 2"; **Approve and record** | "Alex signed up this morning. The agent reads what Alex said and offers one task that fits, with the reason." | What Alex has said, the 40-minute plan, OPP-101 (30 minutes, editing) with its reason; after approval `OB-0001 recorded_not_sent` and a check-in set for Nov 9 |
| 3 | **Go** on "Alex has less time, Nov 25"; **Approve and record** | "Alex wrote that time dropped to 15 minutes a week. The plan changes; nobody had to remember." | The plan at 15 minutes, sourced to `AX-08`, matching Alex's record; the offer is 15 minutes (OPP-203) and says why |
| 4 | **Go** on "Alex pauses appeals, Dec 8"; **Approve and record** | "Alex asked us to pause fundraising emails but keep program updates. Both hold." | `fundraising_appeals` paused, `program_updates` allowed; one reply for Alex as donor and volunteer; no fundraising draft |
| 5 | **Go** on "Jump to Monday, Dec 14" | "Now it is today, the day of the Lab." | The clock at Dec 14, 9:00 am; steps 1 to 4 locked; Alex's survey mention `AX-15` shows only as "Kept out", with no text |
| 6 | **Go** on "A live signup"; **Preset: a worrying message**, **Submit**; then **Preset: Spanish, remote only, about 20 minutes**, **Submit**, **Approve** | "A new signup comes in live. Safety first: a worrying message goes to a person, never to a model. A normal one gets a fitting task the same day." | The safety gate stops the first one with the crisis resources and no draft; the second shows the redacted text, a Spanish remote task with its reason, a Spanish draft, then the outbox response `recorded_not_sent` |
| 7 | **Go** on "The backlog board"; tick a few draft rows, **Approve selected** | "Everyone already in the pipeline gets one next step. The lead approves in batches; the hard cases go to a person." | One row per person: `SU-0044` to the CRO, `SU-0031` to a person with remote tasks listed, `SU-0023` quiet, `SU-0009 + SU-0038` merged, `SU-0047` in Spanish; approved rows show their assignment and outbox ids |
| 8 | **Go** on "Clayton's Monday digest" | "Clayton reads one page on Monday. Every count is checked against the API." | "Counts match API (N checks passed)", the exceptions that need a person, recurring stuck points each with a fix to approve or decline |

Optional inside step 2's app, before step 3: the companion's own **Next follow-up** (Nov 9) and **Nov 18: first task done** buttons move the clock forward too (the thank-you names 35 minutes and the wrong date Alex caught). Do not press its January buttons before step 8: they move the clock past Dec 14 and lock steps 5 to 8.

Optional after step 8, in a terminal: `python prototypes/monday-digest/digest.py --api http://127.0.0.1:8787 --as-of 2026-12-13 --verify --tamper active` prints FAIL and exits 1: the check catches a wrong number.

## If ANTHROPIC_API_KEY is missing

Every step runs without a key; the template path is the default and costs \$0. Skip step 6's Claude parts: the intake page says "No API key: template draft" and its safety gate is keyword-only, so say "with a key, Claude adds a yes/no safety check on the redacted text and polishes the draft; the rules still win". The Alex companion, the board, the gift notice and the digest hide or skip their Claude buttons.
