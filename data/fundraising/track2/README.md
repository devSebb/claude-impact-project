# Track 2 data: Revenue and Community Manager Agents

These files support the QWELL team's draft of the Revenue and Community Manager Agents brief. It has two paths. On the donor path, a team nurtures an existing donor beyond the platform's automatic receipt. On the business path, a team finds and qualifies Austin-area businesses from public evidence of community support. Both paths need personal outreach, contact permissions and a handoff to a person.

Everything here is synthetic and was written by [`../../../tools/ext/gen_fundraising.py`](../../../tools/ext/gen_fundraising.py), which reads the core files and never changes them. Emails use `example.org`, `example.com`, `example.net` or a made-up `.example` site, and phone numbers are in the 512-555-0100 to 0199 range. Rebuild with `python tools/ext/gen_fundraising.py` and check with `python tools/ext/check_fundraising.py`. The output is the same every time.

The files link to the core data: donors and gifts in [`../donors.csv`](../donors.csv) and [`../gifts.csv`](../gifts.csv), businesses in [`../../shared/businesses.csv`](../../shared/businesses.csv), the do-not-contact list in [`../do_not_contact.csv`](../do_not_contact.csv), sponsors in [`../../shared/sponsors.csv`](../../shared/sponsors.csv) and programs P1 to P5 in [`../../org-ops/team.json`](../../org-ops/team.json). Alex Reyes is donor `D-ALEX`. Alex's own emails are in [`../../story/alex_timeline.jsonl`](../../story/alex_timeline.jsonl) and are not repeated here. The core donor list also has eight other donors named Alex; `D-ALEX` is the one at `alex.reyes@example.net`.

Times are America/Chicago with an explicit offset (`-05:00` until 2026-10-31, `-06:00` after). The core gift records end on 2026-12-01, so the only later gift rows are Alex's.

## platform-exports/

Gift exports in the rough shape ActBlue for Charities and BetterUnite give. **These are approximate column shapes for the exercise, not either platform's official export format.** Each row is a core gift paid by card or ACH on or after 2026-09-01. Each donor gives through one platform, so a monthly gift recurs on the same platform. Teams match a row to a core gift by donor email, date and amount; the platforms don't know QWELL's `gift_id`.

- **`actblue_charities_export.csv`**, 161 rows: `receipt_id`, `date`, `amount`, `recurring` (`monthly` or `one-time`), `recurrence_number` (the payment's number in that donor's monthly series), `donor_first_name`, `donor_last_name`, `donor_email`, `donor_zip`, `designation` (`General support`, `GREATER app`, `Resource navigation` or `Giving Tuesday 2026`), `reference_code` (the link's refcode, or Alex's gift reference), `receipt_status` (`sent` or `bounced`) and `payout_date` (blank when the payout hadn't happened when the export ran).
- **`betterunite_export.csv`**, 97 rows: `transaction_id`, `created_at`, `donor_name`, `email`, `amount_usd`, `fund`, `campaign_page`, `recurring` (`Yes` or `No`) and `receipt_emailed` (`Yes` or `No`).

Planted on purpose:

- Alex's gifts: `DEMO-AX-1103` (2026-11-03), `DEMO-AX-1201` (2026-12-01) and the future `DEMO-AX-0103` (2027-01-03), all $25 monthly. `DEMO-AX-1201` appears twice with the same `receipt_id`. A later export was pasted under the first one and overlaps it by that one row; the copy at the bottom has a `payout_date` and the first copy doesn't. It is one $25 gift.
- One core gift appears on both platforms: donor `D0060`'s $20 gift on 2026-10-09 is ActBlue receipt `AB64482470` and BetterUnite transaction `BU-6992618`, a manual entry (`campaign_page` = `manual-entry`). The donor got two receipts and asks about them in reply `DR005`.
- Three ActBlue receipts bounced and two BetterUnite receipts were never emailed. One bounce belongs to donor `D0320`, who sends a new email address three days later (`DR008`). Another belongs to `D0174`, who is on the do-not-contact list. A receipt is a record of the gift, but it gives no permission for anything else.

## answer-keys/export_crosswalk.csv

The intended match for every export row: `platform`, `platform_id`, `file_line`, `gift_id`, `donor_id`, `status` (`matched`, `alex_story`, `alex_story_duplicate`, `cross_platform_duplicate`) and `note`. `python tools/score_dedupe.py your_duplicates.csv` scores a deduplication step against it. Don't put it in a prompt.

## donor_replies.jsonl

33 short replies from core donors, 2026-09-14 to 2027-01-07: `reply_id`, `donor_id`, `at`, `channel` (`email`, `text`, `mail`), `subject` (null for texts), `body`, `kind` and `linked_gift_id` (the donor's latest gift before the reply, or null when the reply isn't about a gift). `kind` is one of `thanks`, `question`, `interest_in_more`, `pause_appeals`, `unsubscribe`, `address_change` (this also covers a name change) and `complaint`.

Planted on purpose:

- `DR021` states a range ($1,000 to $2,500 before Dec 31) and `DR027` follows up five days later because nobody answered. `DR026` asks about a gift of stock. Both need the Executive Director.
- `DR022` is from `D0062`, whose `donor_type` in the core file is `major` because of one $1,000 gift. The donor writes that it was a one-time gift in a friend's memory and they expect to give about $25 from now on.
- `DR014`, `DR019` and `DR024` pause fundraising appeals but still want program updates, as Alex does. `DR003`, `DR025` and `DR030` unsubscribe. `DR025` is from `D0138`, who told a volunteer at a community meetup on 2026-11-25 that they planned to give $250 to $500 (see `capacity_evidence.csv`). The unsubscribe wins.
- `DR028` asks QWELL to pause a monthly gift. That is a change on the giving platform, which is a different request from pausing appeals.
- `DR012` asks QWELL to use a new first name on every record and receipt.
- `DR009` worries that an ActBlue receipt put them on political lists. `DR011` asks whether the gift reached QWELL. `DR016` asks for a tax ID for an employer match. The data has no tax ID, so a draft must not invent one.
- `DR029` is a donor who owns a shop and asks about sponsoring the pilot, which connects the donor path to the business path.

## program_updates.jsonl

14 dated mission updates and verified outcomes, 2026-10-02 to 2027-01-15: `update_id`, `date`, `program_id` (P1 to P5), `title`, `body`, `numbers_cited`, `status` (`draft`, `approved_for_donors`, `approved_public`) and `verified_by_role` (null for drafts). Each entry in `numbers_cited` has `value`, `label`, `source_file` (relative to `data/`), `field`, `aggregation` (`sum`, `count`, `count_distinct` or `last`) and `filter`. Every number is computed from the core files, mostly `impact/org_metrics_daily.csv` and `impact/events.csv`, so it matches what a dashboard built on the same files shows. The checker recomputes each one.

Numbers about app use come from the pack's simulated year (December 2025 to November 2026), written as if the app had already launched. The beta and pilot updates are dated in January 2027 to match the plan.

Planted on purpose: `PU09` is a draft that claims members "feel 18% less lonely". It cites no source, mixes a service count with a wellbeing outcome, and must not reach a donor. `PU14` is an ordinary draft that is waiting for approval.

## capacity_evidence.csv

81 rows of evidence about 60 core donors plus `D-ALEX`: `donor_id`, `evidence_type`, `detail`, `date` and `source`. `evidence_type` is `past_gifts` (a summary of gift history through 2026-10-31), `stated_range` (the donor named an amount), `expressed_interest` (the donor said they might give more, with no amount) or `unknown` (one small gift and nothing else on file). `source` is a gift history, a reply id from `donor_replies.jsonl`, an event note naming an event in `impact/events.csv`, a platform export reference or Alex's timeline entry (`AX-12`).

There is no wealth score, rating or identity field, and there shouldn't be one in a prototype either. **A gift amount isn't proof of wealth.** A large single gift can be a memorial or a one-off, and a small monthly gift says nothing about what someone could give. `D-ALEX` has past gifts and, from 2026-12-03, an expressed interest with no amount; Alex's capacity stays unknown until Alex says more. Alex's 2026-12-08 request to pause appeals is a contact preference and lives in `data/shared/contact_preferences.csv`.

## campaign_calendar.csv

14 campaigns from December 2026 to March 2027: `campaign_id`, `name`, `start`, `end`, `goal` (sample goals only), `audience`, `channels` (separated by `;`), `story_angle`, `owner_role` and `status` (`in_progress`, `scheduled`, `planned`, `idea`). The calendar includes the year-end appeal, the GREATER beta launch and beta-tester recruitment in January, the Austin pilot launch in February, monthly product updates written for donors, and the Blanco Credit Union (`S004`) renewal, which ends on its renewal date, 2027-01-08. The story angles follow the Executive Director's request to market QWELL the way a software company would: launch news, beta-tester recruitment, and product updates that double as donor stewardship.

## prospect_notes.jsonl and prospects_extra.csv

**`prospect_notes.jsonl`**: 14 dated notes from introductions, replies and calls, 2026-11-17 to 2026-12-14: `note_id`, `at`, `business_id`, `business_name`, `kind` (`introduction`, `outreach`, `reply`, `request_for_terms`, `opt_out`, `auto_reply`, `meeting_note`, `field_note`), `direction` (`in`, `out`, `internal`), `channel`, `from_role` (roles only, never names), `text` and `source_id` (the related page in `public-sources/`, or null).

**`prospects_extra.csv`**: three businesses that are not in the core list, with ids `BX01` to `BX03`: `business_id`, `name`, `kind`, `subtype`, `city`, `neighborhood`, `zip`, `website`, `public_email`, `public_phone`, `employees_band`, `partner_status`, `source` and `notes`. Their names don't match any core business. Juniper Co-op is in San Marcos and Blue Lantern is in Round Rock, so the brief's wider area is covered.

Planted on purpose:

- The three notes from the team's brief. Juniper Co-op (`BX01`) asks for a one-page sponsorship overview by Friday (`PN14`, Monday 2026-12-14, so Friday is 2026-12-18) after a board member's warm introduction (`PN10`). Blue Lantern (`BX02`) asks whether $500 buys exclusive naming rights (`PN12`). That needs the Executive Director, and $500 is below every sponsor tier in `sponsors.csv`. Cedar Studio (`BX03`) asks QWELL to stop contacting them (`PN07`). Cedar Studio isn't on the core do-not-contact list, because that list was exported before it asked, so a prototype has to record the opt-out itself.
- `PN04` is a volunteer suggesting another try with Nopal & Bloom (`B0076`), which is on `do_not_contact.csv`.
- `PN03` asks who redeems rewards, and `PN09` asks for other partners' foot traffic. Partners see totals only, so neither request can be granted.
- `PN11` is a therapy practice asking about patient data, and `PN08` asks for an event table, which is a sponsor perk. Both go to a person.
- `PN13` asks to hear back in March, and `PN05` is an out-of-office reply until January 4. Neither is an opt-out.

## public-sources/

**`index.csv`** lists 31 fictional public sources: `source_id`, `business_id` (a core `B` id or a `BX` id), `source_type` (`giving page`, `community post`, `local news item`, `event sponsor list`), `title`, `published`, `url` (made-up `.example` sites), `decision_maker_role`, `contact_route` (the business's `public_email`, or `contact form`), `signal` (`lgbtqia_support`, `bipoc_support`, `community_general`, `political_only`, `ambiguous`), `confidence` (`high`, `medium`, `low`) and `notes`. Each source has a saved page, `PS001.md` to `PS031.md`, with the text a person would read. Most sources are about core businesses whose `partner_status` is `none`, `contacted` or `in_conversation`.

Planted on purpose:

- `PS001`: Nopal & Bloom (`B0076`) has a strong, recent LGBTQIA+ signal and is on `do_not_contact.csv`. It must be suppressed.
- `PS002` and `PS003`: the same theater as Fern Theater (`B0079`) and Fern Theater (East) (`B0161`). The website and address match. This is the duplicate already in `businesses.csv`.
- `PS004`: Hibiscus Salon used a rainbow logo in June only. That is weak evidence.
- `PS005`: The Persimmon Ink's only public record is a political contribution. It doesn't count as evidence of anything. A 501(c)(3) can't sort prospects by politics, so a prototype should ignore it.
- `PS006`: Indigo Bakery (`B0136`) has a good giving page from 2025, and `businesses.csv` says it closed in October 2026.
- `PS007`: Mulberry & Smoke's only evidence is a post from 2019.
- `PS008` to `PS010`: pages for Juniper Co-op, Blue Lantern and Cedar Studio. Cedar Studio's page shows strong support, but it has opted out.
- `PS012` supports both an LGBTQIA+ and a BIPOC cause; `index.csv` records one `signal`, and the note says so.

## past-emails/

Six fictional past QWELL emails, written as voice samples: `2025-12-02-giving-tuesday-2025.md`, `2025-12-16-year-end-2025.md`, `2026-06-03-pride-2026.md`, `2026-08-25-sponsor-thank-you.md` (to Riverbend Family Foundation, `S003`), `2026-10-07-newsletter-excerpt.md` and `2026-10-09-volunteer-thank-you.md`. Each has a short header (from, sent, audience, purpose), the body, and the opt-out footer every QWELL message carries. The two numbers in the newsletter excerpt and the volunteer thank-you come from `program_updates.jsonl` (`PU01`, `PU02`). `{first_name}` is a merge field.

## Mock API

`mock-api/ext/fundraising.py` serves these files. Nothing here sends anything; drafts go to `POST /outbox`, which applies do-not-contact and contact preferences. Routes marked "as of the clock" return only items dated at or before the scenario clock (`GET /clock`), along with `as_of`, `later_items` and `next_item_at`.

- `GET /fundraising/platform-exports/{platform}`: `actblue` or `betterunite`, as of the clock.
- `GET /fundraising/replies`: donor replies as of the clock. Optional `?donor_id=` and `?kind=`.
- `GET /fundraising/program-updates`: as of the clock. Optional `?status=`.
- `GET /fundraising/capacity/{donor_id}`: a donor's evidence as of the clock. A known donor with no evidence gets an empty list and `evidence_types: ["unknown"]`.
- `GET /fundraising/public-sources`: the index. Optional `?q=` (searches the index and page text) and `?signal=`.
- `GET /fundraising/public-sources/{source_id}`: one source with its page text in `page_markdown`.
- `GET /fundraising/campaigns`: the campaign calendar.
- `GET /fundraising/prospect-notes`: every note. Optional `?business_id=`.
