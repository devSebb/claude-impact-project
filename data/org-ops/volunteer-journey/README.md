# The volunteer journey (Track 1, Modern Organization Operations)

These files support the team's draft brief for Modern Organization Operations: a volunteer's path from QWELL's website signup form to a first task and a reason to return, and a Monday digest for the Executive Director. Everything here is invented. Emails use the reserved `example.org`, `example.com` and `example.net` domains or a made-up `.example` website, and phone numbers are in the fictional 512-555-0100 to 0199 range.

The files cover website signups from **September 1 to December 13, 2026**. The snapshot files (`activation_status.csv`, `onboarding_status.csv`, `baseline.json`) describe the end of Sunday, December 13, the evening before the event. They link to the core files in `../` (`volunteers.csv`, `volunteer_shifts.csv`, `team.json`), to `../../fundraising/donors.csv` and `../../shared/businesses.csv`, and to Alex's story in `../../story/`. None of those files are changed.

Regenerate with `python tools/ext/gen_volunteer_journey.py` and check with `python tools/ext/check_volunteer_journey.py`. The output is the same every time.

## Definitions

- **Contribution:** a checked-in shift in `../volunteer_shifts.csv` (for a person linked to a volunteer), or a row in `task_completions.csv`. Shifts with `checked_in` False don't count.
- **active:** at least one contribution in the 45 days up to and including the as-of date.
- **inactive:** contributed before, but not in the last 45 days.
- **never_activated:** has made no contribution yet. This includes people who signed up yesterday and people who were offered a task but haven't done it. It excludes paused and withdrawn people. Use `signed_up` and `onboarding_status.csv` to tell a fresh signup from someone who has been waiting for weeks.
- **paused** and **withdrawn:** set by the signup's `status`, from its `status_updated` date on.
- **As of a date** means the end of that day. The mock API uses the scenario clock's date unless you pass `?as_of=YYYY-MM-DD`.

## Files

- **`signups.csv`**: 70 rows from the website volunteer form. Columns:
  - `signup_id` (`SU-0001` to `SU-0069`, plus `SU-ALEX`), `submitted_at` (America/Chicago with an explicit offset: `-05:00` before November 1, when daylight time ends, and `-06:00` from then on), `first_name`, `last_name`, `email`, `phone` (optional), `zip`.
  - `how_to_help`: the boxes ticked, separated by `;`, from Volunteer, Join the mailing list, Partner my business, Donate and Other. Every row includes Volunteer.
  - `skills_free_text`, `availability_free_text`, `interests_free_text`: the person's own words.
  - `preferred_contact` (`email`, `text` or `phone`) and `ok_to_contact_for`: the contact purposes ticked on the form, separated by `;`, from `volunteer_asks`, `program_updates`, `event_invites` and `fundraising_appeals`. The form is one record of consent. `../../shared/contact_preferences.csv` holds each person's current preference per purpose, including changes made later.
  - `notes`: what a lead wrote down, blank for most rows.
  - `status`: `new` (no reply yet), `contacted` (QWELL replied; the person may have done a one-off task without joining the roster), `placed` (on the volunteer roster), `paused` or `withdrawn`. Counts: 44 contacted, 14 new, 9 placed, 2 withdrawn, 1 paused.
  - `volunteer_id`: blank unless the person joined the roster. Eight rows link to volunteers in `../volunteers.csv` whose status is `new`, with the same name and email; `SU-ALEX` links to `V-ALEX`.
  - Two columns the form doesn't have: `first_reply_on` (the date QWELL first replied, blank if never) and `status_updated` (the date the status or notes last changed). The mock API uses them to show each row as it looked at the clock time.
- **`activation_status.csv`**: 84 rows as of December 13, one per signup plus the 14 volunteers in `../volunteers.csv` with status `new` who joined another way (by email or at an event) and have no signup. Columns: `person_ref` (a `signup_id` or `volunteer_id`), `status` (`active`, `inactive`, `never_activated`, `paused`, `withdrawn`), `signed_up` (submission date, or `joined` for volunteers), `first_task_on`, `last_contribution_on`, `days_to_first_task`, `contributions_90d`. Counts: 14 active, 2 inactive, 65 never activated, 1 paused, 2 withdrawn. Every value is computed from `signups.csv`, `task_completions.csv` and `../volunteer_shifts.csv`.
- **`task_completions.csv`**: 7 remote or one-off tasks done outside the shift log: `completion_id`, `person_ref`, `opp_id`, `completed_on`, `minutes`, `note`. Alex's December newsletter proofread is `TC-005`.
- **`opportunities.csv`**: 30 volunteer opportunities, 25 open and 5 filled, tied to programs P1 to P5 in `../team.json`. Columns: `opp_id`, `title`, `program_id`, `minutes_needed`, `skills`, `remote_ok`, `schedule`, `due`, `owner_role` (one of the five lead roles), `voice_cue` (how QWELL would word the ask), `status`, `posted_on`, `closed_on`. Seventeen open tasks are remote and take 15 to 30 minutes: proofreading, data entry, translating a flyer, checking directory listings. Others are in person, such as photographing a partner place or setting up an event. `OPP-101` is the December newsletter proofread that Alex was offered (task `newsletter-proofread-december` in `../../story/alex_profile.json`).
- **`onboarding_steps.json`**: the onboarding flow from QWELL's December 7 call, in six steps: welcome and intake reply; volunteer agreement and NDA, e-signed; headshot or permission to post (optional, with an easy no); community workspace invite, sent automatically after the agreement; first task offered within 7 days; check-in after the first task. Each step has `owner_role`, `can_be_automated`, `needs_a_person`, a short `draft_message` in QWELL's voice, `minimum_data` and `do_not_collect`. `ops_lead` stands for the General Operations Lead in the team's brief. `team.json` doesn't list that role separately; volunteer tasks sit with the CEO in `../tasks.csv` today.
- **`onboarding_status.csv`**: 82 rows as of December 13, one per person in `activation_status.csv` except the two withdrawn signups. Columns: `person_ref`, `signed_up`, `welcome_reply_on`, `agreement_sent_on`, `agreement_signed_on`, `photo_permission` (`yes`, `no`, `no_answer`, `not_asked`), `workspace_invite_on`, `first_task_offered_on`, `first_task_done_on`, `checkin_on`, `stuck_at` (the first step not done yet, or `paused`; blank when every step is done), `stuck_for_days` (days since the previous step), `stuck_note` (for example "Volunteer agreement unsigned for 12 days") and `lead_touches` (how many times a lead acted by hand for this person: replies, reminders, task offers and check-ins). `stuck_at` is a position, not a judgment. Teams decide how long a wait is too long.
- **`program_notes.md`**: for each program, its current needs, what a good first assignment looks like and voice cues, with opportunity ids.
- **`examples/weekly-digest-sample.md`**: an example of the Executive Director's Monday digest for an earlier week, Monday, November 16, built from these files as of November 15. It shows counts of active, inactive and never-activated people, last week's progress, the exceptions that need the director and next actions. It is an example of the format and not the answer to the track. `examples/weekly-digest-sample.counts.json` holds the same numbers for checking.
- **`baseline.json`**: two planning estimates labelled unverified (25 minutes per signup by hand, 150 leadership minutes per 10 signups), numbers computed from the data (median days to first task: 11, across the 16 people with a first task) and the brief's January measures with their values in this data.

## Things planted on purpose

- **Alex** (`SU-ALEX`, submitted 2026-11-02 at 8:40 am) offers editing help for the newsletter and grant copy, about 40 minutes a week on weekday evenings, and prefers email. QWELL's first reply is the task offer on November 10, eight days later, so Alex misses the 7-day target. Alex finishes the proofread on November 17 and is thanked on November 18. Alex never got the volunteer agreement or the workspace invite (`stuck_at` is `agreement_signed`). The later drop to 15 minutes a week is in `../../story/alex_timeline.jsonl`, not here.
- **A paused signup:** `SU-0023` asked on November 12 to wait until January and not to get volunteer asks before then. The mock API refuses an assignment for a paused person.
- **The same person twice:** `SU-0009` (September 14) and `SU-0038` (October 26) share a name and phone, and the emails differ only in capital letters. Neither got a reply, and the second says so.
- **A business in the volunteer queue:** `SU-0044` is the owner of Saguaro & Root (`B0008` in `businesses.csv`) asking to offer GREATER members a discount. It belongs with the CRO and revenue, not volunteer placement.
- **An accessibility request:** `SU-0031` uses a wheelchair and asks for a step-free site with a seated task, or remote work. The agreement is signed, and no task has been offered since October 24, although several remote tasks fit.
- **A Spanish-language signup:** `SU-0047` wrote entirely in Spanish. The reply went out in English, and the agreement is unsigned.
- **Weeks without a reply:** `SU-0004`, `SU-0016`, `SU-0020`, `SU-0025`, `SU-0033` and `SU-0039` signed up between September 8 and October 28 and never heard back, along with the duplicate and the business above.
- **Remote only:** `SU-0042` can only do one-off online tasks of 15 to 30 minutes and was offered an in-person shift instead.
- **Also a donor:** `SU-0024` is monthly donor `D0076` in `donors.csv`. On the form they asked not to get extra donation emails and didn't tick `fundraising_appeals`, while `donors.csv` still says `email_opt_in` True and `also_volunteers` False. They have done two remote tasks.
- **One-off helpers:** `SU-0001` translated one flyer in September and is now inactive. `SU-0005` checked listings on September 19 and October 3, so they count as active in the November 15 digest and inactive by December 13.
- **Placed but never started:** `SU-0022` (`V0083`) was offered a task on October 15 and `SU-0043` (`V0090`) on November 14. Neither has done it, and nobody has followed up.
- **A missed automatic invite:** `SU-0045` signed the agreement on November 18 and never got the workspace invite.
- **Unsigned agreements:** several people have had the agreement for 12 days or more without signing.

## Mock API (`mock-api/ext/org_ops.py`)

Every route answers as of the scenario clock (`GET /clock`), so a signup appears only once it has been submitted and later replies, placements and notes stay hidden until their date.

- `GET /org/signups` (`?status=`) and `GET /org/signups/{signup_id}` (404 if unknown or not yet submitted).
- `GET /org/activation` (`?status=`, `?as_of=YYYY-MM-DD`): each person's status with the counts and the rule used. `?as_of=2026-12-13` matches `activation_status.csv`, and `?as_of=2026-11-15` matches the example digest.
- `GET /org/opportunities` (`?remote=1`, `?max_minutes=`, `?program_id=`, `?status=`): opportunities posted by the clock date.
- `GET /org/onboarding/steps` and `GET /org/onboarding/status` (`?as_of=`, `?stuck_at=`).
- `POST /org/assignments` with `{"person_ref", "opp_id", "note"?}` records an offer in memory and returns 201. It refuses unknown or not-yet-submitted people and unknown opportunities (404), and paused or withdrawn people, filled or past-due opportunities and repeats (409). `GET /org/assignments` (`?person_ref=`) lists them. Nothing is sent: draft the message and record it with the story extension's `POST /outbox`.
