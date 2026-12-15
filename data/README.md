# The data

Every file here is synthetic. The people, businesses, sponsors, donors, survey answers and numbers were invented by [`../tools/generate_data.py`](../tools/generate_data.py). Emails use the reserved `example.org`, `example.com` and `example.net` domains or a made-up `.example` website, and phone numbers are in the fictional 512-555-0100 to 0199 range. Neighborhood names are real Austin neighborhoods, and street addresses are made up. Any resemblance to a real business or person is a coincidence.

The app data describes a **simulated year of GREATER in Austin, December 2025 to November 2026**, as if the app had already launched. (It hasn't yet: the beta is planned for January.) The org-operations scenario is set on **Monday, December 14, 2026**.

Regenerate everything with `python tools/generate_data.py`, and check it with `python tools/check_data.py`. The output is the same every time.

Each track's agent brief, `tracks/<track>/CLAUDE.md`, lists exactly which files that track uses. The core files described first are shared background; the folders under "The track folders" below hold most of what the briefs need.

## shared/

- **`places.json`**: the 40 partner places in the app's directory, in the app's own shape: `id`, `name`, `kind` (`food_drink`, `care`, `style`, `shop`, `fitness`, `arts`, `services`, `nightlife`), `category_path`, `subtype`, `description`, `address`, `lat`, `lng`, `neighborhood`, `city`, `logo_tint`, `status`. Two extra fields help joins: `business_id` (the row in `businesses.csv`) and `listed_since`.
- **`rewards.json`**: 64 rewards offered by those places, 59 of them active: `id`, `place_id`, `title`, `description`, `points_cost`, `category`, `is_active`, `stock`, `per_member_limit`.
- **`businesses.csv`**: 161 Austin businesses for prospecting. Columns include `name`, `kind`, `subtype`, `neighborhood`, `zip`, `website`, `public_email`, `public_phone`, `instagram`, `employees_band`, `years_open`, `self_identified_tags` (ownership tags a business lists about itself publicly, separated by `;`), `public_signals` (things anyone could see, separated by `;`), `source` and `partner_status` (`partner`, `in_conversation`, `contacted`, `declined`, `none`). Partners have a `place_id`. The Instagram handles are invented and could match a real account by chance, so don't look them up or contact them.
- **`sponsors.csv`**: 24 sponsors: `tier` (Founding, City, Neighborhood, Community), `annual_amount_usd`, `start_date`, `renewal_date`, `status` (`active`, `pending_renewal`, `lapsed`), contact, `perks` (separated by `;`), `relationship_owner_role` (the lead who looks after the sponsor: the CEO from $10,000 up, otherwise the CRO) and `last_contact_date`. For a lapsed sponsor, `renewal_date` is the date it lapsed. The tiers and perks are samples made up for this event.

## org-ops/

- **`inbox.jsonl`**: 34 messages that came in between Wednesday, December 9 and early Monday, December 14: `message_id`, `received_at`, `from_name`, `from_email`, `to`, `subject`, `body`.
- **`answer-keys/inbox_labels.csv`**: the expected `category`, `urgency` (`now`, `today`, `this_week`, `later`), `needs_human`, `owner_role` and a short `note` for each message. `needs_human` is true when a lead has to decide something or reply personally, beyond approving a draft. Score with `tools/score_triage.py`, and don't put this file in a prompt.
- **`team.json`**: the five lead roles (CEO, CTO, CMO, CRO, CFO), their weekly volunteer hours and what each owns, plus QWELL's programs.
- **`tasks.csv`**: the task tracker, including stale and near-duplicate items.
- **`calendar.csv`**: the next few weeks.
- **`grants.csv`**: the grants pipeline with deadlines and fit notes.
- **`budget_monthly.csv`**: budget and actuals by month and category.
- **`volunteers.csv`** and **`volunteer_shifts.csv`**: 140 volunteers (first name and last initial only) with skills, availability and languages, and their shifts over the year.
- **`meeting-notes/`**: three short sets of notes with action items, some of which never reached the tracker.

## fundraising/

- **`donors.csv`**: 420 donors with giving summaries (`first_gift_date`, `last_gift_date`, `gift_count`, `total_given_usd`, `largest_gift_usd`, `recurring_monthly_usd`), `donor_type`, `preferred_channel`, `email_opt_in`, `do_not_contact` and `notes`.
- **`gifts.csv`**: every gift: `donor_id`, `date`, `amount_usd`, `campaign` (Giving Tuesday, Pride, Year-end or General), `method`, `recurring`. The donor summaries are computed from this file.
- **`crm_interactions.csv`**: past outreach to businesses, sponsors and major donors: `entity_type`, `entity_id`, `date`, `channel`, `direction`, `owner_role`, `summary`, `outcome`.
- **`do_not_contact.csv`**: donors and businesses that must not be contacted.

## impact/

- **`org_metrics_daily.csv`**: community-wide daily totals: `new_members`, `total_members`, `members_active_7d` (members who vouched or redeemed in the last 7 days), `vouches`, `places_added`, `redemptions_used`, `points_earned`, `points_redeemed`, `quest_steps_completed`, `volunteer_hours`, `donations_usd`, `events_held`.
- **`place_vouch_stats.json`**: each place's VouchCard numbers as of 2026-11-30, in the app's shape, with the app's privacy rules applied. Vouch counts are public, as in the app. Under 5 vouches, every rating field is null. In `trend`, a month's average is null under 5 vouches, and every month's average is null when the hidden months add up to 1 to 4 vouches.
- **`partner_monthly.csv`**: each partner's monthly report: `redemptions_used`, `check_ins`, `points_redeemed` and `active_rewards`. Counts from 1 to 4 are left blank and listed in `suppressed_fields`, and `points_redeemed` is left blank with them. Each partner sees only its own rows. Vouch counts aren't here because they're already public on the VouchCard.
- **`sponsor_monthly.csv`**: each sponsor's monthly newsletter reach, sponsor page views, events backed and headcount, and `funded_rewards_redeemed` (blank when 1 to 4). Rows cover only the months the sponsor was active.
- **`sponsor_funded_rewards.csv`**: which rewards each sponsor pays for. Current Founding and City sponsors each fund a few popular rewards.
- **`events.csv`**: QWELL events with `type`, `neighborhood`, `headcount` and `volunteers`. `sponsor_ids` lists the sponsors with a table at the event (separated by `;`), matching their tier's perks and the dates they were sponsors, and `partner_place_id` is the host place where there is one.

## privacy/

- **`redemptions.csv`**: 4,504 simulated redemptions over the year: `code`, `reward_id`, `place_id`, `points_spent`, `check_in`, `status` (`used`, `expired`, `cancelled`), `created_at`, `expires_at`, `used_at`, and a random `member_ref`. In the real system a business never sees anything like `member_ref`. It's here so you can study what a log like this could reveal; never send it to Claude. No code here is `active`, because the year is over: the mock API adds `active` for codes issued while it runs.
- **`pos_profiles.csv`**: what each partner has at the counter (`pos_system`, `counter_device`, `internet_at_counter`), `staff_turnover`, `busiest_hours` and what the owner wants from redemption.
- **`survey_responses.csv`**: 3,200 wellbeing survey responses with demographic fields (`zip`, `age_band`, `gender_identity`, `sexual_orientation`, `race_ethnicity`, `disability`, `housing`), three loneliness items scored 1 to 3 with their total (`loneliness_score`, 3 to 9), `part_of_a_community`, `feel_valued_member` (1 to 5) and a few more. The numbers are invented and are not QWELL's research findings.
- **`survey_free_text.jsonl`**: 420 free-text answers. About 4 in 10 contain planted personal details.
- **`answer-keys/free_text_pii.jsonl`**: the planted details for each answer. Score with `tools/score_redaction.py`, and don't put this file in a prompt.

## The track folders

These folders back the four track briefs in [`../tracks/`](../tracks/). Each has its own README with every file, its columns and what was planted. `tools/generate_data.py` builds them after the files above, from `tools/ext/gen_*.py`, and `tools/check_data.py` runs their checks from `tools/ext/check_*.py`.

- [`story/`](story/README.md): Alex, the fictional volunteer and monthly donor the briefs follow from November 2 into January, the scenario clock, and contact preferences by purpose in [`shared/contact_preferences.csv`](shared/contact_preferences.csv) with their history.
- [`org-ops/volunteer-journey/`](org-ops/volunteer-journey/README.md) (track 1): website signups, activation status including people never activated, open volunteer tasks, onboarding steps and status, program notes and a sample weekly digest.
- [`fundraising/track2/`](fundraising/track2/README.md) (track 2): gift exports shaped like the two donation platforms QWELL uses, donor replies, program updates, giving-capacity evidence, a campaign calendar, prospect notes, offline public-source pages for fictional businesses and past fundraising emails.
- [`impact/dashboard/`](impact/dashboard/README.md) (track 3): weekly totals, reach by channel, goals, a metric dictionary, release labels by audience, survey aggregates with a withheld cell, population reach, service requests and a live-drop week.
- [`privacy/recovery/`](privacy/recovery/README.md) (track 4): the four account-recovery privacy cases, the field policy, a research-store sample with marker strings, a withheld aggregate and a public-safe description of how GREATER handles identity.

## Things planted on purpose

- Blanco Credit Union (`S004`, City tier) renews on January 8, 2027, and its marketing director asks for the year's numbers in the inbox (`MSG013`).
- `businesses.csv` has a business that has closed, a duplicate entry with a slightly different name and the same website, and three businesses whose public record should make a person look before anyone reaches out.
- The inbox has a crisis message, an impersonation scam, a major-gift inquiry, a press request, a privacy question and a complaint about a partner.
- Three places are under the 5-vouch floor. One place (Sunflower & Bloom) has 144 vouches but every monthly average in its trend hidden: the months with 5 or more vouches add up to 143, so showing their averages next to the overall average would reveal how the one remaining vouch rated the place.
