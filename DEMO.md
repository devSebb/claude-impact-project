# Demo script

Everything runs on the demo console. One line per click: what to click, what to say.

## Before the demo

```bash
python run_demo.py                    # mock API on 8787, console on http://127.0.0.1:8800
python run_demo.py --mock-port 8897   # if 8787 is busy
```

Open http://127.0.0.1:8800 and sign in with any username and password (the sign-in page is a mock: nothing is checked or stored). Presenter mode is on: each screen shows only the story, and a quiet **Show details** button (bottom right; top right on the console) unfolds everything else. Start with `DEMO_PRESENTER=0 python run_demo.py`, or add `?details=1` to a page's URL, to see every page in full.

Steps 1 to 4 and the close run on Monday, Dec 14 (the event day); the first click moves the scenario clock there, and it only moves forward. To rehearse again: **Show details**, then **Restart rehearsal** on the console (or `python run_demo.py --reset` in a second terminal). The intake page keeps approved signups across rehearsals; the restart does not clear them.

## The script

| # | Click | Say |
|---|---|---|
| 0 | Optional: **Gift notice** (small link under the steps); **Use the test notice**, **Read the notice**, **Approve and save** | "The track's minimum demo: a gift notice becomes a checked record and one thank-you." |
| 1 | **Show the problem** | Read the count on screen: "[N] of [M] people who offered to help QWELL never got started." (computed as of the clock date) |
| 2 | **Open the signup**; **Load: a worrying message**, **Submit signup** | "Safety first: a worrying message goes to a person, with the crisis lines, never to a model." |
| 2 | **Load: Spanish, remote, 20 minutes**, **Submit signup** | "A new person gets a reply in their language and one task that fits what they told us." |
| 2 | **Approve** | "A person approves every message. It is recorded, never sent." |
| 3 | **Open the backlog**; tick a few rows, **Approve selected** | "Everyone already waiting gets one next step that fits; the lead approves them in a batch." |
| 4 | **Open Alex** | "Alex wrote that their weekly time dropped. The plan followed, and the next task fits the new time." (the minutes are on screen) |
| End | **Open Clayton's list** | "On Monday the executive director reads one list: only what needs a person." |

Optional after the close, in a terminal: `python prototypes/monday-digest/digest.py --api http://127.0.0.1:8787 --as-of 2026-12-13 --verify --tamper active` prints FAIL and exits 1: the count check catches a wrong number.

## If ANTHROPIC_API_KEY is missing

Every step runs without a key; the template path is the default and costs \$0. The intake's safety gate is then keyword-only; say "with a key, Claude adds a yes/no safety check on the redacted text and polishes the draft; the rules still win".
