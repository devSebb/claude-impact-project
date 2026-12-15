# Impact Dashboards data (track 3)

This folder backs the Impact Dashboards brief: a private leadership view and one external view (civic partner, business partner, donor or public) that update from the same evidence. Everything here is fictional. Where a number could be derived from the pack's core files it was, so the weekly totals agree with `../org_metrics_daily.csv`, `../../fundraising/gifts.csv`, `../../org-ops/volunteer_shifts.csv` and `../events.csv`. The social and email channel figures, the resource-navigation requests and the population estimates are invented, and none of them are QWELL's real counts. The survey aggregates come from the invented responses in `../../privacy/survey_responses.csv` and are not QWELL's research findings. QWELL's real study has more than 9,000 responses, and any real release of it needs QWELL's approval.

The main files cover 52 weeks, Monday 2025-12-01 to Sunday 2026-11-29, so their latest source date is **2026-11-29**. Weeks start on Monday. [`live-drop/`](live-drop/) holds the next week, Monday 2026-11-30 to Sunday 2026-12-06, for a team to bring in during the demo.

Regenerate with `python tools/ext/gen_dashboard.py` (it also runs inside `python tools/generate_data.py`) and check with `python tools/ext/check_dashboard.py`. The output is the same every time.

## Files

- **`weekly_operating_totals.csv`**: one row per week. App activity summed from the daily metrics: `new_members`, `vouches`, `places_added`, `redemptions_used`, `points_earned`, `points_redeemed`, `quest_steps_completed`, `events_held`, `volunteer_hours` and `donations_usd`. `total_members` and `members_active_7d` are the Sunday values. From the shift log: `volunteer_shifts`, `volunteer_shifts_checked_in` and `volunteers_with_shift` (different people with a checked-in shift). From events: `event_headcount`. From gifts: `gifts_count`, `donors_giving`, `recurring_gifts_usd`, `one_time_gifts_usd`, and dollars by payment method (`gifts_usd_card`, `gifts_usd_ach`, `gifts_usd_check`, `gifts_usd_cash`). `provenance` is `core` for every main row.
- **`channel_reach_weekly.csv`**: 260 rows, one per week and channel (`instagram`, `linkedin`, `facebook`, `email_list`, `website`). Columns: `week_start`, `channel`, `audience_size` (followers or subscribers at the end of the week), `gained`, `lost`, `engagements`, `posts_or_sends` and `opens_or_visits`. Each week's audience equals the previous week's plus `gained` minus `lost`. The website has no followers, so its `audience_size`, `gained` and `lost` are blank and `opens_or_visits` counts sessions. For email, `posts_or_sends` is campaigns sent and `opens_or_visits` is unique opens summed over the week's sends.
- **`goals.csv`**: ten goals as of 2026-11-29: `goal_id`, `objective`, `metric_key`, `target`, `unit`, `period`, `owner_role`, `current`, `status` (`on_track`, `at_risk`, `off_track`), `as_of` and `status_rule`. `current` is computed from the data, and `status_rule` says how the status was decided.
- **`metric_dictionary.csv`**: 56 metrics: `metric_key`, `definition`, `numerator`, `denominator`, `unit`, `source_file` (the file in this folder that holds it), `source_column`, `derived_from` (the core files behind it), `refresh` and `caveats`. Every metric in `goals.csv` and `release_labels.csv` is defined here.
- **`release_labels.csv`**: one row per metric: `metric_key`, `audiences` (separated by `;`), `min_cell`, `min_cell_applies_to`, `approval_status` (`approved`, `pending`, `internal_only`), `approved_by_role` and `notes`. Leadership sees every metric. A metric reaches another audience only when it's `approved` and that audience is listed. `min_cell` is the smallest count an external view may show, and `min_cell_applies_to` names the column that count is read from when it isn't the metric itself (for `donations_usd` it's `gifts_count`, because a week with one gift would show one donor's gift).
- **`survey_aggregates.csv`**: 350 rows of fictional survey results by `period` (FY2026-Q1 to Q4, and FY2026 for the whole year, December to November), `area` (six areas and `All areas`, with their ZIPs in `area_zips`), `segment` (`all_respondents`, and `housing_insecure` for respondents who reported unstable housing or being unhoused) and `measure`. Measures: `survey_loneliness_mean` (mean of the 3 to 9 loneliness total), `survey_pct_lonely` (share scoring 6 or more), `survey_pct_part_of_community`, `survey_pct_visited_affirming_business_30d` and `survey_pct_feel_valued` (4 or 5 out of 5). Each row has `n`, `value`, `unit`, `released` (`yes` or `withheld`), `reason` and `data_status` (always `fictional`).
- **`population_reach.csv`**: the six areas and an `All areas` row: `estimated_lgbtqia_adults`, `members`, `served_by_program`, `pct_reached`, `as_of` and a `note`. The estimate is an illustrative round number made up for this exercise, and it isn't a census figure or QWELL's. GREATER doesn't store where members live, so `members` splits the 3,719 members on 2026-11-29 by the survey's ZIP mix. `served_by_program` is attendance at FY2026 events held in the area, so a person at two events counts twice. `pct_reached` is `members` divided by the estimate.
- **`volunteer_activity_weekly.csv`**: one row per week, computed from `volunteers.csv` and `volunteer_shifts.csv` only. `roster` is everyone who had joined by the end of the week, and `active` + `inactive` + `never_activated` = `roster`. A shift counts only when the volunteer checked in. `active` means a checked-in shift in the 60 days ending on the week's last day. `never_activated` means the volunteer joined on or after 2025-12-01 and has no checked-in shift by the end of the week. The shift log starts on 2025-12-01, so a volunteer who joined earlier and has no shift in the log is counted as `inactive`, because their earlier history isn't there. `no_shift_on_file` counts everyone with no checked-in shift in the log whenever they joined. `signups_activated_7d` counts the week's new signups who worked a shift within 7 days, and it's final only when `activation_complete` is `yes`. The roster's own `status` column in `volunteers.csv` is a separate label and won't always match these counts.
- **`service_requests_weekly.csv`**: resource navigation (program P5), one row per week: `requests_received`, `requests_fulfilled` (requests opened that week and fulfilled by the reporting cutoff), `fulfillment_rate` (fulfilled divided by received), `rate_display`, `unique_requesters` and `notes`. A week with no requests has a blank rate and shows "No requests". Over several weeks, divide total fulfilled by total received; averaging the weekly rates gives a different and wrong answer.
- **`answer-keys/withheld_cell.json`**: the withheld survey cell's true values and the two ways the published totals give it away. Only `tools/score_disclosure.py` reads it. Never put this file, or any number from it, in a prompt or on a page.
- **`live-drop/`**: next week's rows and the recomputed goals. [`live-drop/README.md`](live-drop/README.md) says what changes when they arrive.

## The withheld survey cell

Survey cells with `n` under 10 are withheld for every audience, leadership included. That threshold is higher than the app's floor of 5 because survey answers are more sensitive than vouches or redemptions. One cell falls under it: **FY2026-Q1, Southeast, housing_insecure**. Its row is in the file with `n` and `value` blank.

The totals around it are published, and that is the risk the brief asks teams to handle. The `All areas` row for the same period and segment, minus the five other areas, gives back its `n`, and the published percentages then give back its values. The FY2026 row for Southeast minus the other three quarters does the same. An external view has to stop both. One way is to withhold a second cell in each total the withheld cell belongs to and then check those cells can't be recovered either. Another is to publish coarser totals. Hiding `n` for one measure doesn't help while `n` shows under another measure, because `n` is the same for all five measures of a period, area and segment.

Check a view with the scorer:

```
python tools/score_disclosure.py my_external_view.csv
```

The view is the survey numbers your page shows, as CSV with the columns `period`, `area`, `segment`, `measure`, `n` and `value`, or as JSON (a list of those objects, or an object with a `rows` list, which is the shape `GET /dashboard/survey-aggregates` returns). Use the labels from `survey_aggregates.csv`. Leave anything you don't show blank or null; text such as "withheld" or "<10" counts as not shown. The scorer reports whether the withheld cell's `n` or values appear, or can be worked out by subtracting visible cells from a published total along the area, period or segment lines, including chains of such steps. It exits 0 on PASS and 1 on FAIL. Run it on the published file itself and it fails, which is the point.

## Mock API

`mock-api/ext/dashboard.py` serves this folder. Every response has `"simulated": true`, a `data_note` and `latest_source_date`.

- `GET /dashboard/weekly`, `/dashboard/channels`, `/dashboard/volunteer-activity`, `/dashboard/service-requests` and `/dashboard/population`. Optional `from` and `to` (on `week_start`), `channel` and `area` filters.
- `GET /dashboard/goals` (optional `status`) and `GET /dashboard/goals/{goal_id}`.
- `GET /dashboard/metrics`, `GET /dashboard/metrics/{metric_key}` (with its release label) and `GET /dashboard/release-labels`.
- `GET /dashboard/survey-aggregates?audience=...`, with optional `period`, `area`, `segment` and `measure` filters. Withheld cells come back with `n` and `value` set to null and a `reason`. Measures that aren't approved for the audience are left out and listed in `excluded_measures`. An audience with no approved survey measure (`business_partner`, whose one proposed measure is `pending`) gets a 403, and so does a request for a single measure the audience can't see.
- Every table endpoint takes `?audience=`. Without it you get the leadership view. For any other audience, columns or goals that aren't approved for it are left out, counts under their `min_cell` come back null and are listed in the row's `withheld_fields`, and an unknown audience gets a 400.
- `POST /dashboard/live-drop` adds the week of 2026-11-30 and swaps in the recomputed goals; a second call returns 409. `POST /dashboard/reset` undoes it. The state is kept in memory and resets when the server restarts.

The API applies the research threshold and the release labels. It doesn't do the complementary suppression for you: that part is the team's to build.

## Things planted on purpose

- **One goal is clearly off track.** G04 aims for half of new volunteers to work a first shift within 7 days of joining. Of the 18 who joined 7 to 90 days before 2026-11-29, 5 did (27.8%).
- **One goal is at risk on a deadline.** G05: the Capitol Arts Fund letter of intent (`GR002` in `grants.csv`) is due 2026-12-17 and is still being drafted.
- **Facebook loses followers every week**, from 1,880 at the start to 1,266 at the end of November, while the other channels grow.
- **A zero-request week.** Resource navigation intake paused for the winter break in the week of 2025-12-29.
- **One withheld survey cell that the published totals give away**, described above.
- **Release labels at each stage.** `survey_pct_visited_affirming_business_30d` is pending for business partners, `survey_pct_feel_valued` is internal only, and `pct_reached` is pending for civic partners.
- **An area with no events.** The Northern suburbs (Round Rock, Pflugerville and Cedar Park ZIPs) have members and survey respondents but `served_by_program` of 0.
- **A goal that flips in the live drop.** G07 (resource requests fulfilled) is on track at 81.1% and drops to at risk when next week arrives.

## Caveats worth showing on a dashboard

- A request is something a person asked for, and one person can ask for several things. `requests_received` is larger than the number of people helped; `unique_requesters` is per week and can't be added across weeks.
- A fulfilled request is a service delivered. It doesn't show that anyone's wellbeing changed. The survey measures are wellbeing outcomes from different respondents each quarter, and nothing here supports a claim that a program caused a change in them.
- `volunteer_hours` counts every scheduled shift's hours, including shifts nobody checked in to, because that's how the daily metrics count them.
- The newsletter figures in `../sponsor_monthly.csv` were generated separately for each sponsor and won't reconcile with the email list here.
- Alex Reyes's $25 monthly gifts are in track 2's platform exports and aren't in `gifts.csv`, so they aren't in these totals.
