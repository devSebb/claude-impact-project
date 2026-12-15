"""Track 3 (Impact Dashboards): /dashboard/... endpoints over data/impact/dashboard/.

Every table endpoint takes ?audience= (leadership, civic_partner, business_partner, donor,
public; leadership when left out) and applies release_labels.csv: columns or rows an
audience isn't approved for are left out, and for audiences other than leadership a count
under its min_cell is returned as null and listed in the row's withheld_fields.
POST /dashboard/live-drop appends next week's rows (week of 2026-11-30) and swaps in the
recomputed goals; POST /dashboard/reset undoes it. That state lives in memory only.
Everything served is simulated, and every response says so with its latest source date.
"""
from __future__ import annotations

REL = "impact/dashboard/"
AUDIENCES = ["leadership", "civic_partner", "business_partner", "donor", "public"]
SIM_NOTE = "Simulated data for the QWELL Impact Lab. The figures are invented and aren't QWELL's real numbers."
MAIN_END, LIVE_END, SURVEY_END = "2026-11-29", "2026-12-06", "2026-11-30"
RESEARCH_MIN_CELL = 10
TABLES = {  # endpoint name -> (file, dimension columns, appended by the live drop)
    "weekly": ("weekly_operating_totals.csv", ["week_start", "week_end", "provenance"], True),
    "channels": ("channel_reach_weekly.csv", ["week_start", "channel"], True),
    "volunteer-activity": ("volunteer_activity_weekly.csv", ["week_start", "week_end", "activation_complete"], True),
    "service-requests": ("service_requests_weekly.csv", ["week_start", "week_end", "program_id", "notes"], True),
    "population": ("population_reach.csv", ["area", "area_zips", "as_of", "note"], False),
}
DISPLAY_OF = {"rate_display": "fulfillment_rate"}  # a display column follows the metric it shows


def register(route, ctx):
    load = ctx["csv"]
    lock = ctx["LOCK"]

    def fix(rows):
        for r in rows:  # the shared loader turns a lone ZIP like 78741 into a number
            if "area_zips" in r and r["area_zips"] is not None:
                r["area_zips"] = str(r["area_zips"])
        return rows

    base = {name: fix(load(REL + f)) for name, (f, _, _) in TABLES.items()}
    live_rows = {name: fix(load(REL + "live-drop/" + f)) for name, (f, _, appended) in TABLES.items() if appended}
    goals_main = load(REL + "goals.csv")
    goals_live = load(REL + "live-drop/goals.csv")
    dictionary = load(REL + "metric_dictionary.csv")
    labels_rows = load(REL + "release_labels.csv")
    survey = fix(load(REL + "survey_aggregates.csv"))
    drop = ctx["json"](REL + "live-drop/drop.json")
    labels = {r["metric_key"]: r for r in labels_rows}
    metric_by_key = {r["metric_key"]: r for r in dictionary}
    governed = {}  # file -> {column: metric_key}
    for r in dictionary:
        governed.setdefault(r["source_file"], {})[r["source_column"]] = r["metric_key"]
    state = {"live": False}

    def is_live():
        with lock:
            return state["live"]

    def latest():
        return LIVE_END if is_live() else MAIN_END

    def envelope(audience, latest_date, **payload):
        return {"simulated": True, "data_note": SIM_NOTE, "latest_source_date": latest_date, "live_drop_applied": is_live(),
                "audience": audience, **payload}

    def pick_audience(q):
        a = (q.get("audience") or "leadership").strip().lower()
        return a if a in AUDIENCES else None

    def bad_audience(q):
        return 400, envelope(q.get("audience"), latest(), error="unknown_audience", valid_audiences=AUDIENCES)

    def allowed(metric_key, audience):
        lab = labels.get(metric_key)
        if lab is None:
            return False
        if audience == "leadership":
            return True
        return lab["approval_status"] == "approved" and audience in str(lab["audiences"]).split(";")

    def filter_table(rows, file, dims, audience):
        cols = governed.get(file, {})
        if audience == "leadership":
            return [dict(r) for r in rows], []
        hidden = sorted({c for c in cols if not allowed(cols[c], audience)})
        out = []
        for r in rows:
            row, withheld = {}, []
            for k, v in r.items():
                if k in dims:
                    row[k] = v
                    continue
                metric = cols.get(k) or cols.get(DISPLAY_OF.get(k, ""))
                if metric is None or not allowed(metric, audience):
                    continue
                lab = labels[metric]
                count_col = lab.get("min_cell_applies_to") or k
                if count_col in DISPLAY_OF:
                    count_col = DISPLAY_OF[count_col]
                count = r.get(count_col)
                if lab.get("min_cell") and isinstance(count, (int, float)) and 0 < count < lab["min_cell"]:
                    row[k] = None
                    withheld.append(k)
                else:
                    row[k] = v
            if withheld:
                row["withheld_fields"] = withheld
            out.append(row)
        return out, hidden

    def table_handler(name):
        file, dims, appended = TABLES[name]

        def handler(q, body):
            audience = pick_audience(q)
            if audience is None:
                return bad_audience(q)
            rows = list(base[name])
            if appended and is_live():
                rows += live_rows[name]
            if q.get("from"):
                rows = [r for r in rows if str(r.get("week_start", "")) >= q["from"]]
            if q.get("to"):
                rows = [r for r in rows if str(r.get("week_start", "")) <= q["to"]]
            if q.get("channel"):
                rows = [r for r in rows if r.get("channel") == q["channel"]]
            if q.get("area"):
                rows = [r for r in rows if str(r.get("area", "")).lower() == q["area"].lower()]
            out, hidden = filter_table(rows, file, dims, audience)
            extra = {"columns_not_approved_for_audience": hidden} if hidden else {}
            src = MAIN_END if name == "population" else latest()
            return 200, envelope(audience, src, source_file=REL + file, count=len(out), rows=out, **extra)
        return handler

    for name in TABLES:
        route("GET", r"/dashboard/" + name)(table_handler(name))

    @route("GET", r"/dashboard")
    def dashboard_index(q, body):
        live = is_live()
        return 200, envelope("leadership", latest(), endpoints=[
            "GET /dashboard/weekly", "GET /dashboard/channels", "GET /dashboard/goals", "GET /dashboard/goals/{goal_id}",
            "GET /dashboard/metrics", "GET /dashboard/metrics/{metric_key}", "GET /dashboard/release-labels", "GET /dashboard/population",
            "GET /dashboard/volunteer-activity", "GET /dashboard/service-requests", "GET /dashboard/survey-aggregates?audience=...",
            "POST /dashboard/live-drop", "POST /dashboard/reset"],
            audiences=AUDIENCES, source_freshness=drop["source_freshness"] if live else None)

    def goals_for(audience):
        rows = goals_live if is_live() else goals_main
        return [dict(r) for r in rows if allowed(r["metric_key"], audience)]

    @route("GET", r"/dashboard/goals")
    def get_goals(q, body):
        audience = pick_audience(q)
        if audience is None:
            return bad_audience(q)
        rows = goals_for(audience)
        if q.get("status"):
            rows = [r for r in rows if r["status"] == q["status"]]
        return 200, envelope(audience, latest(), as_of=latest(), count=len(rows), rows=rows)

    @route("GET", r"/dashboard/goals/(?P<goal_id>[A-Za-z0-9-]+)")
    def get_goal(q, body, goal_id):
        audience = pick_audience(q)
        if audience is None:
            return bad_audience(q)
        all_rows = goals_live if is_live() else goals_main
        g = next((r for r in all_rows if r["goal_id"] == goal_id), None)
        if g is None:
            return 404, envelope(audience, latest(), error="not_found", goal_id=goal_id)
        if not allowed(g["metric_key"], audience):
            return 403, envelope(audience, latest(), error="not_approved_for_audience", goal_id=goal_id)
        return 200, envelope(audience, latest(), goal=dict(g), metric=metric_by_key.get(g["metric_key"]))

    @route("GET", r"/dashboard/metrics")
    def get_metrics(q, body):
        return 200, envelope(None, latest(), count=len(dictionary), rows=[dict(r) for r in dictionary])

    @route("GET", r"/dashboard/metrics/(?P<metric_key>[A-Za-z0-9_]+)")
    def get_metric(q, body, metric_key):
        m = metric_by_key.get(metric_key)
        if m is None:
            return 404, envelope(None, latest(), error="not_found", metric_key=metric_key)
        return 200, envelope(None, latest(), metric=dict(m), release_label=dict(labels[metric_key]))

    @route("GET", r"/dashboard/release-labels")
    def get_labels(q, body):
        audience = q.get("audience")
        rows = [dict(r) for r in labels_rows]
        if audience:
            a = pick_audience(q)
            if a is None:
                return bad_audience(q)
            rows = [r for r in rows if allowed(r["metric_key"], a)]
        return 200, envelope(audience, latest(), count=len(rows), rows=rows)

    @route("GET", r"/dashboard/survey-aggregates")
    def get_survey(q, body):
        audience = pick_audience(q)
        if audience is None:
            return bad_audience(q)
        measures = sorted({r["measure"] for r in survey})
        ok = [m for m in measures if allowed(m, audience)]
        excluded = [{"metric_key": m, "approval_status": labels[m]["approval_status"],
                     "why": ("approved for other audiences only" if labels[m]["approval_status"] == "approved"
                             else f"release label is {labels[m]['approval_status']}")} for m in measures if m not in ok]
        note = (f"Cells with n under {RESEARCH_MIN_CELL} are withheld for every audience. The published totals can still let a "
                "reader work out a withheld cell by subtraction, so an external view must also withhold a complementary cell or "
                "publish coarser totals. Check a view with tools/score_disclosure.py.")
        if q.get("measure") and q["measure"] in measures and q["measure"] not in ok:
            return 403, envelope(audience, SURVEY_END, error="not_approved_for_audience", metric_key=q["measure"],
                                 approval_status=labels[q["measure"]]["approval_status"])
        if not ok:
            return 403, envelope(audience, SURVEY_END, error="no_survey_measures_approved_for_audience", excluded_measures=excluded)
        rows = [r for r in survey if r["measure"] in ok]
        for f in ("period", "area", "segment", "measure"):
            if q.get(f):
                rows = [r for r in rows if str(r[f]).lower() == q[f].lower()]
        out = []
        for r in rows:
            row = {k: r[k] for k in ("period", "period_start", "period_end", "area", "area_zips", "segment", "measure", "n", "value",
                                      "unit", "released", "reason", "data_status")}
            if row["released"] != "yes":
                row["n"] = row["value"] = None
            out.append(row)
        return 200, envelope(audience, SURVEY_END, fictional=True, research_min_cell=RESEARCH_MIN_CELL, disclosure_note=note,
                             excluded_measures=excluded, count=len(out), rows=out)

    @route("POST", r"/dashboard/live-drop")
    def post_live_drop(q, body):
        with lock:  # envelope() takes the lock too, so build responses after leaving this block
            already = state["live"]
            state["live"] = True
        if already:
            return 409, envelope("leadership", LIVE_END, error="already_applied",
                                 hint="The week of 2026-11-30 is already in. POST /dashboard/reset to start over.")
        return 200, envelope("leadership", LIVE_END, applied=True, week_start=drop["week_start"], week_end=drop["week_end"],
                             latest_source_date_before=MAIN_END, files=drop["files"],
                             rows_added={name: len(rows) for name, rows in live_rows.items()},
                             goal_status_changes=drop["goal_status_changes"], giving_tuesday=drop["giving_tuesday"],
                             source_freshness=drop["source_freshness"])

    @route("POST", r"/dashboard/reset")
    def post_reset(q, body):
        with lock:
            was = state["live"]
            state["live"] = False
        return 200, envelope("leadership", MAIN_END, reset=True, live_drop_was_applied=was)
