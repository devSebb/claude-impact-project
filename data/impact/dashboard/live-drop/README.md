# Live drop: the week of 2026-11-30

These files are the next week of the dashboard data, Monday 2026-11-30 to Sunday 2026-12-06, for a team to bring in while the judges watch. Like everything in this folder they are fictional. Bringing them in moves the latest source date from 2026-11-29 to 2026-12-06.

## How to bring it in

Append the one-week files to the matching files in the folder above and replace `goals.csv`:

- `weekly_operating_totals.csv`: one row to append.
- `channel_reach_weekly.csv`: five rows to append, one per channel.
- `volunteer_activity_weekly.csv`: one row to append.
- `service_requests_weekly.csv`: one row to append.
- `goals.csv`: all ten goals recomputed as of 2026-12-06. Replace the old file.
- `drop.json`: what changed, how fresh each source is, and the goal status changes, for a page or an agent to read.

With the mock API, `POST /dashboard/live-drop` does the same thing and `POST /dashboard/reset` takes it back out. Bring the drop in once: a second POST returns 409, and a pipeline that appends twice should notice the repeated `week_start`.

The metric dictionary, release labels, survey aggregates and population reach don't change. Research releases are quarterly, and the survey's study year ended on 2026-11-30.

## What changes when it arrives

- **G07 flips from on_track to at_risk.** The week had 34 resource-navigation requests and 15 were fulfilled by the new cutoff (44.1%). Over the four weeks ending 2026-12-06, 70 of 102 requests were fulfilled (68.6%), against a target of 75%. Over the four weeks ending 2026-11-29 it was 73 of 90 (81.1%). G07's owner is the CEO, who runs resource navigation (program P5).
- **Giving Tuesday arrives.** `gifts.csv` has 64 gifts totalling $23,345 on 2026-12-01, and they all land in this week's `donations_usd`. None of them is a recurring gift.
- **Email activity spikes.** The list gains 87 subscribers and loses 13, with three sends that week. Facebook keeps losing followers.
- **Four new volunteers sign up** (on December 1, 2 and 5), and none has a shift yet, so `never_activated` rises from 7 to 11.

G04 stays off track and G05 stays at risk. No other goal changes status.

## Sources don't all refresh together

A dashboard should show each source's own freshness, and this week makes that visible:

- The core daily metrics end on 2026-11-30. The app counts for December 1 to 6 (new members, vouches, redemptions, points and quest steps) are simulated by the drop, and the weekly row's `provenance` is `core_and_simulated`.
- `gifts.csv` and `volunteers.csv` run through the week.
- The volunteer shift log hasn't been updated past 2026-11-30, so the week shows only that day's 4 hours, and nobody who signed up in December can show as activated yet.

`drop.json` lists the freshness of each source under `source_freshness`.
