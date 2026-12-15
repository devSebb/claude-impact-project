"""
prototypes/ops-cockpit/finance_model.py — QWELL's donations-in vs spending-out model, from the pack data.
======================================================================================================

Every number is recomputed here from the fictional pack files; none is typed in. Each metric carries
its source, period, definition and denominator, like every figure in the cockpit.

WINDOW: fiscal year 2026 = Dec 2025 to Nov 2026, the 12 months budget_monthly.csv covers, so inflows
and outflows are compared over the SAME months. Gifts dated after the window (Giving Tuesday Dec 1 2026,
the pasted DEMO-017 notice on Dec 10 2026, Alex's future Jan 3 2027 gift) are reported, not totalled.

INFLOWS = the deduplicated gift ledger
  1. data/fundraising/gifts.csv: QWELL's own record of every gift (no repeated gift_id).
  2. The platform exports (ActBlue-style, BetterUnite-style) list card/ACH gifts that are ALREADY in
     gifts.csv (track2 README: "Teams match a row to a core gift by donor email, date and amount").
     Each export row is matched to a core gift; a matched row adds $0. A row repeated inside an
     export (same platform id) or listed on both platforms is a duplicate (metrics.gift_dedup, the
     same rule as the operations curation's dup findings). Only an unmatched, non-duplicate row
     dated inside the window would add money; the count is reported either way.
  3. Gift notices pasted into the finance ledger (gestalt DB, artifact kind=gift_record, recorded):
     counted only if dated inside the window and not already in gifts.csv.
  Cross-check: the weekly donations_usd in data/impact/dashboard/weekly_operating_totals.csv must
  equal the ledger's weekly sums.

OUTFLOWS = data/org-ops/budget_monthly.csv rows with type=expense, actual_usd.

RUNWAY: the pack has NO cash balance. Runway = cash balance / net monthly burn, so it is shown as
a formula with the balance left for a person to enter; it is never assumed.
"""
from __future__ import annotations

import csv
import statistics
from collections import Counter, defaultdict
from datetime import date

import metrics

DATA = metrics.DATA
LEDGER = DATA / "fundraising" / "gifts.csv"
DONORS = DATA / "fundraising" / "donors.csv"
BUDGET = DATA / "org-ops" / "budget_monthly.csv"
WEEKLY = DATA / "impact" / "dashboard" / "weekly_operating_totals.csv"
FY_START, FY_END = date(2025, 12, 1), date(2026, 11, 30)
FY = "FY2026 (Dec 2025 to Nov 2026)"


def _rows(p):
    with open(p, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _in_fy(d: str) -> bool:
    return FY_START.isoformat() <= d[:10] <= FY_END.isoformat()


def _rel(p):
    return metrics._rel(p)


def compute(pasted_notices: list[dict] | None = None) -> dict:
    """The whole model. ``pasted_notices``: finance ledger rows from the gestalt DB (fields dicts)."""
    ledger = _rows(LEDGER)
    email_of = {d["donor_id"]: d["email"].lower() for d in _rows(DONORS)}
    core_keys = Counter((email_of.get(g["donor_id"], ""), g["date"][:10], f"{float(g['amount_usd']):.2f}") for g in ledger)

    # ---- platform exports: match to the ledger, find duplicates (same rule as the curation dup findings)
    dedup = metrics.gift_dedup()
    dup_lines = {(d["platform"], d["line"]) for d in dedup["duplicates"]}
    exports = []
    for platform, fname, idc, em, amt, dt in [("ActBlue", "actblue_charities_export.csv", "receipt_id", "donor_email", "amount", "date"),
                                              ("BetterUnite", "betterunite_export.csv", "transaction_id", "email", "amount_usd", "created_at")]:
        for i, r in enumerate(_rows(metrics.EXPORTS / fname)):
            exports.append({"platform": platform, "line": i + 2, "id": r[idc], "email": r[em].lower(),
                            "day": r[dt][:10], "amount": float(r[amt])})
    matched, unmatched, dups = [], [], []
    left = Counter(core_keys)
    for e in exports:
        if (e["platform"], e["line"]) in dup_lines:
            dups.append(e)
            continue
        k = (e["email"], e["day"], f"{e['amount']:.2f}")
        if left[k] > 0:
            left[k] -= 1
            matched.append(e)
        else:
            unmatched.append(e)
    add_from_exports = [e for e in unmatched if _in_fy(e["day"])]

    # ---- pasted notices (finance ledger in gestalt): counted only inside the window and not in gifts.csv
    pasted = pasted_notices or []
    pasted_in = [p for p in pasted if _in_fy(p.get("date", ""))]

    fy_gifts = [g for g in ledger if _in_fy(g["date"])]
    raised_core = sum(float(g["amount_usd"]) for g in fy_gifts)
    raised = raised_core + sum(e["amount"] for e in add_from_exports) + sum(float(p["amount"]) for p in pasted_in)
    after_window = [g for g in ledger if g["date"] > FY_END.isoformat()]

    # ---- outflows + booked income (budget actuals)
    budget = _rows(BUDGET)
    months = sorted({r["month"] for r in budget})
    spend_m = {m: sum(float(r["actual_usd"]) for r in budget if r["month"] == m and r["type"] == "expense") for m in months}
    income_m = {m: sum(float(r["actual_usd"]) for r in budget if r["month"] == m and r["type"] == "income") for m in months}
    gifts_m = {m: sum(float(g["amount_usd"]) for g in fy_gifts if g["date"][:7] == m) for m in months}
    budget_gifts_m = {m: sum(float(r["actual_usd"]) for r in budget if r["month"] == m and r["category"] == "Individual gifts")
                      for m in months}
    spend = sum(spend_m.values())
    income = sum(income_m.values())
    spend_by_cat = Counter()
    for r in budget:
        if r["type"] == "expense":
            spend_by_cat[r["category"]] += float(r["actual_usd"])
    burn_avg = spend / len(months)
    burn_3m = sum(spend_m[m] for m in months[-3:]) / 3
    net_don = raised - spend
    net_all = income - spend
    deficit_months = [m for m in months if gifts_m[m] < spend_m[m]]

    # ---- breakdowns of the FY ledger
    by_method, by_campaign = Counter(), Counter()
    rec = one = 0.0
    for g in fy_gifts:
        a = float(g["amount_usd"])
        by_method[g["method"]] += a
        by_campaign[g["campaign"]] += a
        if g["recurring"] == "True":
            rec += a
        else:
            one += a

    # ---- weekly trend + reconciliation with weekly_operating_totals.csv
    weekly = _rows(WEEKLY)
    wk = []
    mismatches = []
    for r in weekly:
        s = sum(float(g["amount_usd"]) for g in ledger if r["week_start"] <= g["date"][:10] <= r["week_end"])
        wk.append({"week": r["week_start"], "donations": float(r["donations_usd"]),
                   "recurring": float(r["recurring_gifts_usd"]), "one_time": float(r["one_time_gifts_usd"])})
        if abs(s - float(r["donations_usd"])) > 0.005:
            mismatches.append({"week": r["week_start"], "weekly_file": float(r["donations_usd"]), "ledger": s})
    vals = [w["donations"] for w in wk]
    med = statistics.median(vals)
    mad = statistics.median([abs(v - med) for v in vals]) or 1.0
    spikes = [w for w in wk if (w["donations"] - med) / (1.4826 * mad) > 5]    # robust z > 5

    # ---- anomalies the finance role flags to the chief_of_staff
    anomalies = []
    if dups:
        anomalies.append({"kind": "dedup correction", "severity": "warn",
                          "text": f"{len(dups)} platform export rows are duplicates (${sum(e['amount'] for e in dups):,.2f}); "
                                  "excluded so they are not double-counted. "
                                  + "; ".join(f"{d['platform']} {d['id']} line {d['line']}" for d in dups)})
    anomalies.append({"kind": "dedup correction", "severity": "info",
                      "text": f"{len(matched)} of {len(exports)} export rows are gifts already in gifts.csv; adding them "
                              f"would have double-counted ${sum(e['amount'] for e in matched):,.2f}."})
    for s in spikes:
        anomalies.append({"kind": "spike", "severity": "info",
                          "text": f"Week of {s['week']}: ${s['donations']:,.0f} donated vs a typical ${med:,.0f} "
                                  "(robust z > 5). Check it is a real campaign week before reading it as a trend."})
    gap = {m: round(gifts_m[m] - budget_gifts_m[m], 2) for m in months if abs(gifts_m[m] - budget_gifts_m[m]) > 0.5}
    if gap:
        anomalies.append({"kind": "books do not reconcile", "severity": "high",
                          "text": f"budget_monthly.csv 'Individual gifts' actuals differ from the gift ledger in {len(gap)} of "
                                  f"{len(months)} months (largest gap {max(gap, key=lambda m: abs(gap[m]))}: "
                                  f"${max(gap.values(), key=abs):,.0f}). Finance should reconcile the books before this model "
                                  "is used for decisions."})
    if mismatches:
        anomalies.append({"kind": "weekly totals mismatch", "severity": "high",
                          "text": f"{len(mismatches)} weeks of weekly_operating_totals.csv disagree with the ledger."})
    if unmatched:
        anomalies.append({"kind": "unmatched export rows", "severity": "warn",
                          "text": f"{len(unmatched)} export rows match no gift in gifts.csv "
                                  f"({', '.join(sorted({e['email'] for e in unmatched}))[:200]}); {len(add_from_exports)} fall "
                                  "inside the window and are added, the rest are dated after it."})

    src_ledger, src_budget = _rel(LEDGER), _rel(BUDGET)
    M = lambda key, label, value, unit, source, definition, denominator: {   # noqa: E731
        "key": key, "label": label, "value": round(value, 2), "unit": unit, "period": FY,
        "source": source, "definition": definition, "denominator": denominator}
    metrics_out = [
        M("total_raised", "Total raised (deduplicated)", raised, "usd",
          f"{src_ledger} + unmatched export rows + finance ledger notices",
          "Gifts dated in FY2026 in the gift ledger; export rows already in the ledger and duplicate rows add $0.",
          f"{len(fy_gifts)} ledger gifts + {len(add_from_exports)} export rows + {len(pasted_in)} pasted notices"),
        M("total_spend", "Total spend", spend, "usd", src_budget, "Sum of expense actual_usd.",
          f"{len(months)} months x {len(spend_by_cat)} expense categories"),
        M("net_donations", "Net: donations minus spend", net_don, "usd", f"{src_ledger}; {src_budget}",
          "Total raised (deduplicated) minus total spend.", f"{len(months)} months"),
        M("booked_income", "All booked income", income, "usd", src_budget,
          "Sum of income actual_usd (individual gifts, sponsorships, grants, events) as booked in the budget.",
          f"{len(months)} months"),
        M("net_all_income", "Net: booked income minus spend", net_all, "usd", src_budget,
          "All booked income minus total spend.", f"{len(months)} months"),
        M("burn_avg", "Monthly spend (average)", burn_avg, "usd/month", src_budget, "Total spend / months.",
          f"{len(months)} months"),
        M("burn_3m", "Monthly spend (last 3 months)", burn_3m, "usd/month", src_budget,
          f"Average spend over {', '.join(months[-3:])}.", "3 months"),
        M("recurring_share", "Recurring share of donations", 100 * rec / (rec + one) if rec + one else 0, "%",
          src_ledger, "Recurring gift dollars / all gift dollars in FY2026.", f"${rec + one:,.0f} raised in the ledger"),
    ]
    return {
        "as_of": "2026-12-13 (pack snapshot)", "period": FY, "fictional": True,
        "metrics": metrics_out,
        "monthly": [{"month": m, "donations": gifts_m[m], "spend": spend_m[m], "booked_income": income_m[m],
                     "budget_individual_gifts": budget_gifts_m[m]} for m in months],
        "weekly": wk,
        "by_method": [{"label": k, "value": v} for k, v in by_method.most_common()],
        "by_campaign": [{"label": k, "value": v} for k, v in by_campaign.most_common()],
        "spend_by_category": [{"label": k, "value": v} for k, v in spend_by_cat.most_common()],
        "recurring_vs_one_time": {"recurring": rec, "one_time": one},
        "dedup": {"export_rows": len(exports), "matched_to_ledger": len(matched), "duplicates": len(dups),
                  "duplicate_usd": sum(e["amount"] for e in dups), "matched_usd": sum(e["amount"] for e in matched),
                  "unmatched": len(unmatched), "unmatched_added": len(add_from_exports),
                  "pasted_notices": len(pasted), "pasted_in_window": len(pasted_in),
                  "duplicate_rows": [{k: d[k] for k in ("platform", "id", "line", "email", "day", "amount")} for d in dups]},
        "reconciliation": {"weekly_vs_ledger_mismatched_weeks": len(mismatches), "weeks": len(wk),
                           "budget_vs_ledger_gap_months": gap},
        "runway": {"cash_balance": None,
                   "note": "No cash balance in the pack. Runway = cash balance / net monthly burn. Enter a balance to "
                           "compute it; nothing is assumed.",
                   "net_burn_donations_only": round(burn_avg - raised / len(months), 2),
                   "net_burn_all_income": round(burn_avg - income / len(months), 2),
                   "months_donations_below_spend": deficit_months},
        "after_window": {"ledger_gifts": len(after_window), "ledger_usd": sum(float(g["amount_usd"]) for g in after_window),
                         "pasted_notices": len(pasted) - len(pasted_in)},
        "anomalies": anomalies,
        "sources": [src_ledger, _rel(DONORS), _rel(metrics.EXPORTS / "actblue_charities_export.csv"),
                    _rel(metrics.EXPORTS / "betterunite_export.csv"), src_budget, _rel(WEEKLY)],
    }


if __name__ == "__main__":
    import json
    m = compute()
    print(json.dumps({k: m[k] for k in ("metrics", "dedup", "reconciliation", "runway", "after_window")}, indent=1, default=str))
    for a in m["anomalies"]:
        print("ANOMALY", a["severity"], a["kind"], "-", a["text"][:200])
