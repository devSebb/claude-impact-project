# Live signup intake (PROTOTYPE-INTAKE)

A presenter types a new volunteer signup and the agent shows each step it takes, in order. It answers the root cause in the team README: a new signup gets a reply and a fitting first task the same day, with a person approving it.

All data is synthetic. Nothing is sent: approving records the person and offer in a local JSON file and the message in the mock outbox (`POST /outbox`, purpose `volunteer_asks`), which delivers nothing.

## Run

Python 3.9 or newer, standard library only. From the repo root:

```bash
python mock-api/server.py                                   # mock on 8787, leave running
python prototypes/intake/app.py --clock event_day           # page on http://127.0.0.1:8805
python prototypes/intake/test_intake.py                     # starts its own mock on a free port
```

Options and defaults: `python prototypes/intake/app.py --help`; `MOCK_API` also sets the mock URL. Open tasks are read as of the mock clock, and `--clock` only moves it forward. At the clock's start (November 2) few tasks are posted; `event_day` (December 14) is the demo setting.

## The steps

1. **Safety gate, first.** The free text and name are checked against the crisis keywords of `next-step-board/app.py` and `alex-companion/companion.py` (merged at import, so they stay in sync) plus indirect phrasings such as "don't want to be here", "not safe" and "can't keep going", and a few Spanish ones. A hit hands the signup to a person with the crisis resources in `RESOURCES` (`app.py`), taken from the starter pack's `GUARDRAILS.md`. No draft is written and nothing goes to a model. With an API key and no keyword hit, Claude is asked one yes/no question on the redacted text ("possible crisis, or unsure?"); anything but NO is the same hand-off.
2. **Redaction.** The page shows exactly what a model would see: only skills, availability and interests, with the typed name, emails, phones and ZIPs removed (the board's `redact()`, with the typed name passed as extra names).
3. **Consent.** `GET /contact-preferences` wins when it knows the email (do-not-contact, paused or opted out means no draft); otherwise the form's "OK to email me about volunteer tasks" tick. The mock outbox only warns (`no_consent_on_record`) for a new person, so the page shows that warning; the tick is kept in the store.
4. **Match.** Open tasks from `GET /org/opportunities` as of the mock clock, filtered and ranked by the board's `match_opps()`: minutes parsed from the availability text (English or Spanish; the top of a range wins), remote need, language (a Spanish signup gets only Spanish tasks) and skill words. One-line reason. No fit means a hand-off with no draft.
5. **Draft** in QWELL's voice, in Spanish if they chose or wrote Spanish, from QWELL with an opt-out line. Without a key the page says "No API key: template draft".
6. **Approve.** Re-checks that the edited draft names QWELL and the opt-out, then `POST /outbox` and, if recorded, writes the person and offer to `prototypes/intake/data/store.json` (git-ignored). The mock has no signup endpoint and `/org/assignments` refuses unknown people, hence the local store. The page shows the outbox response.

An email that is not on example.org, example.com, example.net or a `.example` site is refused before any step runs.

## Demo steps

1. Start the mock and the app as above; open the address the app prints.
2. **Preset: a worrying message**, then **Submit**: one step, the safety gate, and the hand-off card with the resources. No redaction, match or draft.
3. **Preset: Spanish, remote only, about 20 minutes**, then **Submit**: the redacted text, the Spanish 30-minute remote translation task with its reason, a Spanish draft.
4. Edit the draft, press **Approve**: the outbox response (`recorded_not_sent`, with its warnings) and the store path.

## Claude (optional) and cost

With `ANTHROPIC_API_KEY` set and `anthropic` importable, the model in `MODEL` (`app.py`) makes two calls per signup: the yes/no safety flag on the redacted fields, and a polish of the template with the first name replaced by `{first_name}`. The rules win: a polish that drops the placeholder, "QWELL" or the opt-out line, or adds a number the template lacks, is discarded. The page prints tokens and cost at `PRICE_IN` and `PRICE_OUT` in `app.py` (USD per million tokens). No measured figure yet. No key was available when this was built, so the Claude path is tested only with a stand-in for the API call.

## Files

- `app.py`: the steps, approve, and the web server.
- `page.html`: the page.
- `test_intake.py`: the tests; each test name says what it covers.
- `data/store.json`: created on the first approval; git-ignored.
