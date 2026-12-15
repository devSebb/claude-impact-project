# Track 1 local UI API

Run `./run_demo.sh` from the repository root. Use the five loopback URLs it prints. The launcher prefers port 8788 for the data API and chooses a free port if another instance owns 8788. The four UI servers follow that choice. When starting them separately, set `QWELL_DATA_API` to the data API URL and point `MOCK_API` at the same local mock as the data API (default `http://127.0.0.1:8902`). The data API's `--mock` option takes precedence.

## Contract

- Use JSON over HTTP. The UI never needs a CSV, a database, or a call to the internal mock on 8902. The mock contains synthetic contact details. Keep it out of UI requests.
- Responses are identity-free for the pack. Use `vol_ref` as the person ID and `chosen_name` as the display name. `SU-` signup IDs join to the mock's `person_ref`. Multiple signups can resolve to one person. Roster-only records use their original volunteer IDs for the join. References are random and change on reload.
- **Only `POST :8788/outbox/approved` records a message.** A person reviews each draft and supplies `approved_by`. The board and companion forward approvals there. Include QWELL and an opt-out instruction in the body. No delivery takes place. Never provide a recipient address.
- Contact purposes are `volunteer_asks`, `program_updates`, `event_invites` and `fundraising_appeals`. A `direct_reply` needs the ID of an actual inbound message from that person. Only `allowed` permits recording. Treat `blocked`, `hold_for_person`, missing links and connection failures as holds. Show the `blocked` and `hold` reasons. A possible crisis goes directly to a person with the resources in the flag.
- POST JSON with `Content-Type: application/json`. Responses use JSON and `Cache-Control: no-store`. Errors contain `error`, for example `{"error":"a_person_must_approve"}` (403). A refusal can include a nested `decision` (409). A failed dependency can return 502 or 503. The CSV download, HTML pages, forms and Markdown export are separate from this JSON contract.
- Browsers on `http://localhost:5173`, `http://127.0.0.1:5173`, `http://localhost:3000` and `http://127.0.0.1:3000` can call every route. Set `QWELL_UI_ORIGINS` to a comma-separated replacement list. OPTIONS returns 204. Allowed origins receive their exact origin, `Vary: Origin`, methods GET/POST/OPTIONS and header Content-Type. Other origins receive no CORS headers. The data API also checks Host.

Examples show selected fields. IDs are illustrative. Read the current reference and scenario clock before approving.

## 8788 · Data API

| Method | Path | Purpose | Example response |
|---|---|---|---|
| GET | `/` | Discover routes | <code>{<br>"routes":[{"method":"GET","path":"/health"}]<br>}</code> |
| GET | `/health` | Check both services | <code>{<br>"ok":true,"people":83,"mock_api":true<br>}</code> |
| GET | `/summary` | Pipeline and review counts | <code>{<br>"people":83,"signups":70,"needs_person":1<br>}</code> |
| GET | `/volunteers` | Filter by `pipeline`, `language`, `needs_person`, `remote_only` or `also_donor` | <code>{<br>"count":83,"volunteers":[{"vol_ref":"V-G4WD94","chosen_name":"Alex","source_refs":["SU-ALEX"]}]<br>}</code> |
| GET | `/volunteers/{vol_ref}` | Redacted signups, flags and purpose overrides | <code>{<br>"vol_ref":"V-G4WD94","chosen_name":"Alex","flags":[]<br>}</code> |
| GET | `/volunteers/{vol_ref}/agent-context` | Minimal drafting context and any reason to stop | <code>{<br>"reply_language":"en","agent_may_draft":true,"why_not":[]<br>}</code> |
| GET | `/volunteers/{vol_ref}/contact-check?purpose=program_updates` | Check the current purpose before drafting | <code>{<br>"decision":"allowed","blocked":[],"hold":[]<br>}</code> |
| GET | `/people/{system}/{external_id}` | Resolve a signup, volunteer, donor or person ID. Unknown links return 404 | <code>{<br>"vol_ref":"V-G4WD94"<br>}</code> |
| GET | `/signups/{SU-id}` | Read a redacted signup with its link | <code>{<br>"source_ref":"SU-ALEX","vol_ref":"V-G4WD94"<br>}</code> |
| GET | `/flags` | Filter by `route` or `flag` | <code>{<br>"count":1,"flags":[{"source_ref":"SU-0044","route":"cro"}]<br>}</code> |
| GET | `/audit?limit=20` | Most recent vault accesses with actor, reason and timestamp | <code>{<br>"entries":[{"actor":"preference_check","action":"resolve_contact","vol_ref":"V-G4WD94"}]<br>}</code> |
| POST | `/intake` | Add one synthetic form, or replay an existing signup ID | <code>{<br>"source_ref":"SU-T8","result":"new","vol_ref":"V-J4WD94","flags":[]<br>}</code> |
| POST | `/outbox/approved` | Recheck purpose and human approval, then record once in the mock (201) | <code>{<br>"approved_by":"Operations lead","outbox":{"id":"OB-0001","to":"V-G4WD94","status":"recorded_not_sent"}<br>}</code> |

Use `signup`, `volunteer`, `donor` or `person` for `system`. For example, `/people/donor/D-ALEX` and `/people/person/P-ALEX` resolve to the same reference as `/signups/SU-ALEX`.

Intake accepts a JSON object up to 64 KiB with signup-form columns. Supply `signup_id`, `submitted_at`, `first_name` and at least one synthetic contact route. Use semicolon-separated `ok_to_contact_for`. Unknown or forbidden columns return 422. A new intake changes the local stores only. The mock scenario and its historical counts remain fixed.

Example approved request after a person reviews the text. Substitute the current `vol_ref`. The optional channel is `email` or `sms`. Include a subject for email.

```json
{
  "vol_ref": "V-G4WD94",
  "purpose": "program_updates",
  "subject": "December programs",
  "body": "From QWELL. Our December program update is ready. Reply STOP to opt out.",
  "approved_by": "Operations lead",
  "related_id": "SU-ALEX",
  "channel": "email"
}
```

## 8801 · Gift notice

| Method | Path | Purpose | Example response |
|---|---|---|---|
| GET | `/api/state` | Approved gifts, duplicate flags and total | <code>{<br>"gifts":[],"flags":[],"total":"0.00","claude":false<br>}</code> |
| POST | `/api/parse` | Parse `{"text":"…"}` into a review row, cleaned source and thank-you | <code>{<br>"row":{"amount":"250.00","reference":"DEMO-017"},"missing":[],"duplicate":null<br>}</code> |
| POST | `/api/approve` | Save reviewed `row` and optional `thank_you`. Duplicate returns 409 with state | <code>{<br>"status":"added","result":{"id":"G-0001"},"state":{"total":"250.00"}<br>}</code> |
| POST | `/api/gifts/{id}/thank-you` | Save `{"thank_you":"…"}` locally | <code>{<br>"id":"G-0001","thank_you":"Thank you for supporting QWELL. Reply STOP to opt out."<br>}</code> |
| POST | `/api/polish` | Pass `row` and `thank_you`. The demo keeps the template | <code>{<br>"thank_you":"Thank you for supporting QWELL. Reply STOP to opt out.","info":{"used":"template"}<br>}</code> |
| POST | `/api/inbox` | Read platform notices at the scenario time. Accepts `{}` or a local `mock_url` | <code>{<br>"notices":[{"message_id":"AX-09","vol_ref":"V-G4WD94","row":{"amount":"25.00"}}]<br>}</code> |
| POST | `/api/check-csv` | Check `{"csv":"…"}` or use `{}` for the pack export. Saves nothing | <code>{<br>"duplicates":[{"reference":"DEMO-AX-1201","duplicate":true}]<br>}</code> |
| POST | `/api/reset` | Clear this local gift ledger and its flags | <code>{<br>"gifts":[],"flags":[],"total":"0.00"<br>}</code> |

A row has `date`, `donor` (display label), `amount`, `purpose` and `reference`. Save a gift only after reviewing it. Gift approval saves a ledger entry and a draft, with no outbox action. `GET /api/export.csv` downloads the ledger as `text/csv`.

## 8802 · Next-step board

| Method | Path | Purpose | Example response |
|---|---|---|---|
| GET | `/api/board` | Current rows, activation totals and recurring problems | <code>{<br>"rows":[{"ref":"SU-ALEX","chosen_name":"Alex","vol_ref":"V-G4WD94","minutes":15}]<br>}</code> |
| POST | `/api/approve` | Rebuild the board and review a batch of edited drafts | <code>{<br>"results":[{"ref":"SU-0042","status":201,"result":"recorded, not sent","outbox":"OB-0002"}]<br>}</code> |

Post an array of objects with `ref`, `subject`, `body` and `approved_by` (default `Operations lead`). Copy the reviewed draft to `body`. Inspect each result for a hold, assignment, warnings or outbox ID. Mixed batches return 200 with a status for each row. A wholly rejected batch returns its first error status.

## 8803 · Alex companion

| Method | Path | Purpose | Example response |
|---|---|---|---|
| GET | `/api/state` | Clock, plan, offers, follow-ups, purpose preferences, draft and recorded items | <code>{<br>"vol_ref":"V-G4WD94","plan":{"minutes_per_week":15},"kept_out":["AX-15"]<br>}</code> |
| POST | `/api/jump` | Advance with `{"to":"appeals_paused"}` or an ISO timestamp with offset | <code>{<br>"ok":true,"now":"2026-12-08T09:00:00-06:00"<br>}</code> |
| POST | `/api/approve` | Record a reviewed draft at the current clock (201) | <code>{<br>"ok":true,"outbox":{"to":"V-G4WD94","status":"recorded_not_sent"}<br>}</code> |
| POST | `/api/reset` | Reset the shared clock and outbox with `{}` | <code>{<br>"ok":true,"now":"2026-11-02T09:00:00-06:00"<br>}</code> |

For approval send `clock` (the string in `draft.clock`), `subject`, `body` and `approved_by`. The server rebuilds the offer. A stale clock or absent draft returns 409. A reviewer can also supply a separate message with `purpose` set to `program_updates` or `fundraising_appeals`. This never creates an assignment. After Dec 8 the latter returns 409 with the pause reason. Earlier jumps reset the shared clock and outbox first. Mock assignments persist until the mock restarts.

## 8804 · Monday digest

| Method | Path | Purpose | Example response |
|---|---|---|---|
| GET | `/api/digest?as_of=2026-12-13` | Return counts, exceptions, recurring problems, January measures and the CLI checks | <code>{<br>"people":84,"checks":[{"name":"active on 2026-12-13 vs GET /org/activation","expected":14,"got":14,"pass":true}]<br>}</code> |

The date defaults to December 13. Use `YYYY-MM-DD`. That snapshot has 16 checks. Other dates have only the checks with a source available for that date. Inspect every `pass` before displaying a verified total. The digest counts 84 source records, matching the mock. The board merges two signups into one person and displays 83 rows. `GET /digest.md` returns Markdown.

## Compatibility with the demo console

The team's separate `python3 run_demo.py` launcher starts the same four interfaces and data API alongside the console and its typed intake demo. Run one launcher at a time. The console owns the scenario clock, so Alex rejects resets and backward jumps in that mode. The console uses its own `.local/console` stores. The [typed intake demo](../prototypes/intake/README.md) on 8805 accepts synthetic form fields and provides raw test presets. It is outside the five-port identity-free UI contract. Its approved messages also go through the data API.
