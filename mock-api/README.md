# GREATER mock API

A small local server that serves the synthetic data in [`../data`](../data) with the same field names as the real GREATER API. It needs Python 3.9 or newer and nothing else.

```
python mock-api/server.py                     # http://127.0.0.1:8787
python mock-api/server.py --port 9000
python mock-api/server.py --code-seconds 30   # reward codes expire after 30 seconds instead of 15 minutes
```

Open `http://127.0.0.1:8787/` to list every endpoint. The full description is in [`openapi.yaml`](openapi.yaml). Responses are JSON, CORS is open, and nothing is logged.

## Endpoints

### Places and rewards (as members see them)

- `GET /places?kind=&neighborhood=&query=`: approved places. `kind` is one of `food_drink`, `care`, `style`, `shop`, `fitness`, `arts`, `services`, `nightlife`.
- `GET /places/{place_id}`
- `GET /places/{place_id}/stats`: the place's VouchCard numbers. When a place has fewer than 5 vouches, `vouch_count` is shown and every rating field is `null`, as in the app. In `trend`, each month shows its vouch count, and its average only when that month has 5 or more.
- `GET /rewards?category=&place_id=`: active rewards, each with `places: {name}`.
- `GET /rewards/{reward_id}`

### Impact (aggregates for dashboards)

- `GET /impact/org/daily?from=YYYY-MM-DD&to=YYYY-MM-DD`: community-wide daily totals for the simulated year (2025-12-01 to 2026-11-30).
- `GET /impact/places/{place_id}/monthly`: one partner's monthly report (redemptions, check-ins, points). Counts from 1 to 4 come back as `null` and are named in `suppressed_fields`.
- `GET /impact/sponsors`: all sponsors' public records. Contact details stay in `data/shared/sponsors.csv` and aren't served here.
- `GET /impact/sponsors/{sponsor_id}/monthly`: one sponsor's months, and the events where they had a table. Months outside the sponsorship are left out.

### Redeeming a reward (in memory, resets on restart)

Member side:

- `POST /redemptions` with `{"reward_id": "...", "check_in": false}` returns a code like `QW-7F3K` that lasts 15 minutes. The mock doesn't check points. The 15 minutes run on the real clock (`created_at` and `expires_at` are real UTC times), not the scenario clock, so moving the scenario clock doesn't expire a code.
- `POST /redemptions/{id}/cancel`

Counter side. A code only works at the place that issued it, and a code from another place looks exactly like an unknown code:

- `GET /staff/places/{place_id}/codes/{code}` returns the code, the reward's title and description, the status (`active`, `used`, `expired`, `cancelled`), the expiry time and when it was used. It never returns anything about the member. Codes are matched without regard to case, spaces or the dash (`qw 7f3k` and `QW7F3K` both find `QW-7F3K`), and a badly typed code is just `unknown_code`.
- `POST /staff/places/{place_id}/codes/{code}/redeem` marks the code used. Using it again returns `409`.

## Try it

```
curl -s http://127.0.0.1:8787/places?kind=food_drink | head -40
curl -s -X POST http://127.0.0.1:8787/redemptions -H "Content-Type: application/json" -d "{\"reward_id\": \"<a reward id>\"}"
curl -s http://127.0.0.1:8787/staff/places/<its place_id>/codes/QW-XXXX
```

## Errors

Every error is JSON with an `error` field: `400` for a bad body, `404` for something unknown (`not_found`, `unknown_code`, `no_such_endpoint`), `405` for the wrong method, `409` when a code can't be used.

## What the mock leaves out

- There is no sign-in. The real API uses an emailed sign-in link and a session token, and member endpoints (`/me`, vouching, quests) need one. They aren't part of this event.
- Points balances aren't tracked.
- Stats come from a fixed snapshot dated 2026-11-30, the same way the real app serves a daily snapshot.

## Endpoints for the four tracks

`server.py` also loads every file in `ext/`. Each adds one area's endpoints; `GET /` lists all of them (74 in total). The data behind each is described in the README linked here.

- `/clock`, `/story/alex`, `/contact-preferences`, `/outbox`, `/test-inbox`: the shared scenario clock (it starts at 2026-11-02 09:00 Central and only moves forward; `POST /clock/advance`, `POST /clock/reset`), Alex's story up to the clock, contact preferences as of the clock, and an outbox that records messages, refuses opted-out or paused purposes, and never sends anything. See [`../data/story/README.md`](../data/story/README.md).
- `/org/...` (track 1): signups, activation, opportunities, onboarding, assignments. See [`../data/org-ops/volunteer-journey/README.md`](../data/org-ops/volunteer-journey/README.md).
- `/fundraising/...` (track 2): platform exports, replies, program updates, capacity evidence, public sources, campaigns, prospect notes. See [`../data/fundraising/track2/README.md`](../data/fundraising/track2/README.md).
- `/dashboard/...` (track 3): weekly totals, channels, goals, metrics, release labels, survey aggregates by `?audience=`, population, volunteer activity, service requests, and `POST /dashboard/live-drop` / `reset`. See [`../data/impact/dashboard/README.md`](../data/impact/dashboard/README.md).
- `/devices/...`, `/recovery/...`, `/research/...`, `/inspect/...`, `/privacy/...` (track 4): the two-phone recovery mock and the field-policy check. See [`../data/privacy/recovery/README.md`](../data/privacy/recovery/README.md).

`openapi.yaml` still describes only the core endpoints above.

To try one area without starting a server: `python tools/ext/_try.py story GET /clock` (any file name in `ext/` in place of `story`).
