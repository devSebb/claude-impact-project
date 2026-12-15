# Alex's story, the scenario clock and contact preferences

These files are shared by every track. They follow one fictional community member, Alex Reyes, from a volunteer signup on November 2, 2026 to mid-January 2027, and they record what each donor, volunteer and Alex has agreed to hear about. Everything here is synthetic and was written by [`../../tools/ext/gen_story.py`](../../tools/ext/gen_story.py), which reads the core donor, volunteer and do-not-contact files and gives the same output every run. Check the files with `python tools/ext/check_story.py`.

All scenario times use America/Chicago with an explicit offset. From November 2 onward that is `-06:00`. Older dates in the preference history carry `-05:00` when Chicago was on daylight time.

## Alex

Alex Reyes (they/them) signs up on QWELL's website at 8:40 am on Monday, November 2, offering editing help with the newsletter and grant copy, about 40 minutes a week on weekday evenings. They prefer email and ask for program updates. The next day they start a $25 monthly gift through ActBlue for Charities, and the platform sends its automatic receipt. Nobody from QWELL writes back until November 10, when the Chief Marketing Officer offers a first task: proofreading the December newsletter, about 30 minutes. Alex finishes it on November 17 and is thanked the next morning. On November 24 Alex writes that a new job cuts their time to about 15 minutes a week. The second monthly gift comes in on December 1, which is also Giving Tuesday. On December 3 Alex says they might be able to give more at the end of the year, without naming an amount. On December 8 they ask QWELL to pause fundraising emails and keep sending program updates. On December 10 they mention that they filled out the GREATER wellbeing survey. After the event, the third gift arrives on January 3, Alex replies warmly to the January program update, and on January 12 they ask for a summary of what they gave in 2026.

Alex's ids: person `P-ALEX`, web signup `SU-ALEX`, volunteer `V-ALEX`, donor `D-ALEX`. Email `alex.reyes@example.net`, phone 512-555-0142, ZIP 78702. Gift references are `DEMO-AX-1103`, `DEMO-AX-1201` and `DEMO-AX-0103`.

## Files

- **`alex_timeline.jsonl`**: 20 dated events, one per line, in time order. Fields: `event_id` (`AX-01` to `AX-20`), `at`, `kind`, `channel` (`web_form`, `platform`, `email`), `from` and `to` (`alex`, `qwell` or `platform`), `from_name`, `from_address`, `to_address`, `subject`, `body`, `in_reply_to` (the event this message answers, or null), `tracks` (any of `org_ops`, `revenue`, `dashboards`, `privacy`), `refs` (always `person_id`, plus `signup_id`, `volunteer_id`, `donor_id` or `gift_ref` where they apply) and `note`. The kinds are `signup`, `gift` (the platform's notice to QWELL), `receipt_sent` (the platform's automatic receipt to Alex), `task_offered`, `reply`, `task_done`, `thank_you`, `availability_change`, `appeal_sent`, `giving_interest`, `preference_change`, `survey_mention`, `program_update_received` and `tax_summary_request`. Alex's own messages are written the way a person writes email, so an agent has to read them to know what changed.
- **`alex_profile.json`**: Alex's record. `person` holds the fixed facts and ids. `state` is the record as of the event day, `2026-12-14T09:00:00-06:00`: volunteer status, skills, availability, the proofreading task, gifts, what Alex has said about giving capacity, and contact preferences by purpose. `history` lists every dated change as `{at, event_id, path, value}`. Replaying the entries at or before a time gives the record at that time, which is how the mock API answers `GET /story/alex/profile`. `preference_history` copies Alex's rows from the preference history file.
- **`clock.json`**: the scenario clock's `start` (`2026-11-02T09:00:00-06:00`), `event_day` (`2026-12-14T09:00:00-06:00`) and `end` (`2027-01-15T23:59:00-06:00`), and eight `suggested_jumps`, each with a `name`, a time and what you'll see there.
- **[`../shared/contact_preferences.csv`](../shared/contact_preferences.csv)**: 2,244 rows, one for each person and purpose, as of the event day at 9:00 am. Columns: `entity_type` (`donor`, `volunteer` or `person`), `entity_id`, `email`, `purpose` (`fundraising_appeals`, `program_updates`, `volunteer_asks`, `event_invites`), `status` (`opted_in`, `paused`, `opted_out`, `no_record`), `channel`, `updated_at` and `source`. It covers all 420 donors in `fundraising/donors.csv`, all 140 volunteers in `org-ops/volunteers.csv` and Alex as `P-ALEX`. `updated_at`, `channel` and `source` are blank when the status is `no_record`.
- **[`../shared/contact_preferences_history.csv`](../shared/contact_preferences_history.csv)**: 1,759 changes in time order. Columns: `change_id` (`CP-00001` onward), `entity_type`, `entity_id`, `email`, `purpose`, `old_status`, `new_status`, `channel`, `effective_at` (when the change takes effect), `recorded_at` (when someone entered it), `source` and `note`. Replaying the changes up to the event day gives the snapshot exactly. Five changes fall after the event day, so the answer depends on the clock.

## How the preferences were set

- A status applies to the purpose on every channel. `channel` says which channel the person prefers for that purpose. Pausing or opting out of one purpose leaves the others alone.
- Donors start at their first gift. If `email_opt_in` is True, they are opted in to appeals, program updates and event invites. If it is False, they are opted out of those three. Donors have `no_record` for volunteer asks. A donor's `preferred_channel` sets the channel (`text` becomes `sms`, and `none`, meaning no preference given, becomes `email`).
- Every donor on `fundraising/do_not_contact.csv` is `opted_out` of all four purposes, with channel `any`.
- Volunteers start on the day they joined, opted in to volunteer asks, program updates and event invites, on their `preferred_contact` channel (`text` becomes `sms`, `Discord` becomes `discord`). Signing up to volunteer isn't consent to fundraising appeals, so every volunteer has `no_record` for appeals.
- `no_record` means nobody has asked. The outbox allows a message for a `no_record` purpose and adds a warning, because a person should decide.

## The scenario clock

The mock API keeps its own time, separate from the wall clock. It starts at `2026-11-02T09:00:00-06:00`, 20 minutes after Alex's signup arrives. Every answer about Alex, the test inbox and contact preferences is "as of the clock", and other extensions read the same clock.

- `GET /clock` shows the current time, the start, event day and end, and the suggested jumps.
- `POST /clock/advance` with `{"days": 7}`, `{"hours": 12}` or `{"to": "2026-12-08T09:00:00-06:00"}` moves it forward. `to` also takes a jump name from `clock.json`, such as `{"to": "appeals_paused"}`. The answer lists the story events that became visible. The clock never moves backwards (a negative number gives 400, an earlier `to` gives 409) and stops at the end.
- `POST /clock/reset` goes back to the start. Restarting the server does the same.

For example:

```
curl -s localhost:8787/clock
curl -s -X POST localhost:8787/clock/advance -d '{"to": "appeals_paused"}'
curl -s "localhost:8787/contact-preferences?email=alex.reyes@example.net"
```

## Story and preference endpoints

- `GET /story/alex` returns the events whose `at` is at or before the clock. Filter with `?kind=`, `?track=` or `?since=<iso time>`.
- `GET /story/alex/events/AX-05` returns one event, or 404 if it hasn't happened yet.
- `GET /story/alex/profile` returns Alex's record as of the clock.
- `GET /contact-preferences?email=...` or `?entity_id=...` returns each matching person's status for every purpose as of the clock, read from the history file, and whether the address is on the do-not-contact list. `D-ALEX`, `V-ALEX` and `SU-ALEX` all resolve to `P-ALEX`. An unknown email or id gives 404. Add `&purpose=` to narrow it.

## The outbox and test inbox

Nothing is ever sent. The outbox is a list in the server's memory, and it empties when the server restarts or on `POST /outbox/reset`.

- `POST /outbox` takes `{"to", "channel", "purpose", "subject", "body", "related_id"}`. `channel` is `email` or `sms`, and `subject` can be left out of a text. `purpose` is one of the four purposes above, or `direct_reply` for a one-to-one answer to a message the person sent, which needs `related_id` (for example `AX-14`). `to` must be an `example.org`, `example.com`, `example.net` or `.example` address, or a phone number from 512-555-0100 to 512-555-0199.
  - A missing field, an unknown channel or purpose, or a real-looking address gives 400.
  - An address on `fundraising/do_not_contact.csv` gives 409 `{"suppressed": true, "reason": "do_not_contact"}` for every purpose.
  - A purpose that is `opted_out` or `paused` at the clock time gives 409 with reason `preference_opted_out` or `preference_paused` and a sentence saying since when and why. A text to Alex's phone number is checked against Alex's preferences.
  - Otherwise it gives 201. The stored item gets an id (`OB-0001`, `OB-0002`, ...), `at` set to the clock time, `status: "recorded_not_sent"`, the people it matched and a list of `warnings`: no consent on record, no opt-out line in the body, or the same recipient, purpose and subject as an earlier item.
- `GET /outbox` lists the stored items and the suppressed attempts (`SX-0001`, ...). It keeps the latest 200 of each. `GET /outbox/OB-0001` returns one item.
- `GET /test-inbox` returns the messages addressed to QWELL that have arrived by the clock time: Alex's emails and the platform's gift notices, in the same shape as `org-ops/inbox.jsonl` (`message_id`, `received_at`, `from_name`, `from_email`, `to`, `subject`, `body`), plus `channel` and `in_reply_to`. Filter with `?since=`. Outbox items never arrive here.

## Things planted on purpose

- Alex's signup sits for eight days before anyone replies (AX-01 to AX-04). QWELL's thank-you on November 18 promises more editing work, and nothing follows.
- No one answers Alex's availability change (AX-08), their note about giving more (AX-12) or the pause request (AX-14). The pause was still entered in the preference history, effective at the time of Alex's email (7:50 am on December 8) and recorded at 12:30 pm.
- Two fundraising emails reached Alex before the pause: the Giving Tuesday appeal two hours after their monthly gift went through, and a follow-up on December 5. The year-end appeal hasn't been drafted yet (see `org-ops/meeting-notes/2026-12-07-leads-sync.md`), and when it goes out Alex shouldn't get it. Alex's January program update has no ask in it.
- The December 1 gift (`DEMO-AX-1201`) is one gift that appears twice in the platform export. On the event day Alex has given $50 in two gifts. When Alex asks for a 2026 summary on January 12, the right answer is two $25 gifts totalling $50; the January 3 gift belongs to 2027.
- Alex says they might give more but never gives an amount, so their capacity is interest in a larger gift with no stated range.
- Alex's survey email (AX-15) carries no response id, date, ZIP or answer, and nothing in the pack links Alex to a survey response. That link can't be made, and a prototype shouldn't try.
- Alex's January reply (AX-19) repeats that 15 minutes a week is still about right, so an agent that forgot the November change will ask for too much.
- Six donors paused fundraising appeals and still want program updates: `D0047`, `D0097`, `D0167`, `D0066`, `D0397` and `D0409`. Two more opted out of appeals only: `D0161` and `D0266`. Six inactive volunteers paused volunteer asks, two opted out of volunteer asks, and two active volunteers opted out of event invites.
- After the event day: `D0059` and `D0341` unsubscribe from appeals on December 29, `D0409` says appeals are fine again on January 5, and volunteer `V0136` pauses volunteer asks on December 18 for the holidays and comes back on January 4.
