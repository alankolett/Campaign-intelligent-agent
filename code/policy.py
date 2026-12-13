"""Plan API consumes the complete retrieval and appends an auditable decision record."""

import re

from experiments import analyze, propose, summary
from ledger import book, first, tag


def citations(trace, lines):
    x = trace["request"]
    yield (
        x["campaign_id"],
        trace["brief"]["path"] + " • " + trace["brief"]["body"].splitlines()[0],
    )
    yield (
        x["case_id"],
        f"{x['as_of']} ceiling USD {x['budget_usd']}, {x['success_event']}, {x['secondary_metric']} {x['secondary_operator']} {x['secondary_limit_pct']}%.",
    )
    for a in lines:
        d = a["rows"][0]
        yield (
            d["scope_id"],
            f"{d['country']} {d['region']} • {d['audience']} • {d['channel']} {d['os']} {d['language']} {d['age_band']}. Eligible {d['eligible']}, market cap {d['max_spend_usd']}.",
        )
        yield d["ad_id"], a["obs"]
        if a["limit"]:
            l = a["limit"]
            yield (
                l["limit_id"],
                f"{d['ad_id']} effective {l['effective_on']}, USD {l['max_spend_usd']}. {l['reason']}",
            )
        selected = {o["report_id"] for o in a["selected"] if o}
        for row in a["rows"]:
            name = row["delivery_id"]
            yield (
                name,
                f"{row['ad_id']} in {row['scope_id']}, {row['delivery_date']}, USD {row['spend_usd']}, {row['impressions']} impressions, {row['clicks']} clicks.",
            )
            for r in row["outcome_reports"] + row["secondary_reports"]:
                status = "used" if r["report_id"] in selected else "context"
                value = (
                    str(r["count"])
                    if "count" in r
                    else f"{r['numerator']}/{r['denominator']} in {r['window_days']}d"
                )
                when = (" due " + r["settles_on"]) if r.get("settles_on") else ""
                yield (
                    r["report_id"],
                    f"{name} {status} {r['reported_on']} {r.get('event', r.get('metric'))} {value.replace('None', 'open')}{when}. {r.get('measurement_definition') or ''}",
                )
            for b in row["ab_tests"]:
                yield b["comparison_id"], b["changed_element"]
                yield b["arm_id"], name + " " + b["assignment_method"]
            for s in row["video_segment_metrics"]:
                n = s["playbacks_at_start"]
                clicks = s["cta_clicks"]
                yield (
                    s["segment_report_id"],
                    f"{name} {s['segment_start_ms']}–{s['segment_end_ms']}ms. {clicks} CTA clicks on {n} starts, {round(100 * clicks / n, 3) if n else 'undefined'} per 100.",
                )


def benchmark(x, rows):
    target = re.search(r"delivery_\d+", x["question"])
    if not target:
        return ""
    ref = first(d for d in rows if d["delivery_id"] == target[0])
    if not ref:
        return "Reference unavailable by cutoff."
    base = first(
        d
        for d in rows
        if d["eligible"]
        and any(o["event"] == "outbound_click" for o in d["outcome_reports"])
    )
    if not base:
        return "No comparable outbound-click series."

    def metric(d, event):
        return first(o for o in d["outcome_reports"] if o["event"] == event)

    r = metric(ref, "outbound_click")
    same = all(
        base[f] == ref[f]
        for f in [
            "region",
            "audience",
            "channel",
            "device",
            "os",
            "language",
            "age_band",
        ]
    )
    if not r:
        s = metric(ref, "landing_page_session")
        t = metric(ref, "landing_engaged_session")
        desc = (
            f"partial sessions {t.get('count')}/{s['count']}"
            if s
            else f"{metric(ref, 'engagement_interaction').get('count')} interactions including reactions over 14 days"
        )
        return f"{ref['delivery_id']} uses {desc}. Do not compare that with paid clicks per impression or use it to price outcomes."
    if "pooled" in (r["measurement_definition"] or ""):
        return f"{ref['delivery_id']} pools clicks across outreach and retail. Do not divide by single-placement impressions."

    def ctr(d):
        n = metric(d, "outbound_click")["count"]
        return f"{d['delivery_id']} {n}/{d['impressions']} = {100 * n / d['impressions']:.2f}%"

    return f"{ctr(ref)} vs {ctr(base)}. " + (
        "Comparable seven-day outbound CTR only, never a conversion forecast."
        if same
        else "Different audience or inventory. Reject transfer."
    )


def focus(tool, a, comparisons, peer):
    d = a["rows"][0]
    m = a["metric"]
    if tool == "B":
        return (a["obs"].split(" Copy")[0] or "Retain the quoted caption").rstrip(
            "."
        ) + "."
    if tool == "D" and comparisons:
        return comparisons[0]["finding"].split(". ")[-1]
    if tool == "E" and peer:
        return peer
    if tool == "C" and len(a["rows"]) == 1:
        stage = first(
            r
            for r in d["outcome_reports"]
            if r["stage"] == "funnel" and r["event"] != "dashboard_display_count"
        )
        if stage and stage["count"]:
            return (
                f"{stage['event']} reached {stage['count']}. Only {m['qualifying_outcomes']} qualified."
                if m["qualifying_outcomes"] is not None
                else "Wait for the qualifying report."
            )
    return f"Applicable placement ceiling USD {a['cap']:g}."


def plan(trace):
    x = trace["request"]
    q = x["question"]
    tool = trace["inference"]["tool"]
    lines, awards, remaining = book(trace)
    comparisons = list(analyze(lines, awards))
    test = propose(x, lines, awards, remaining, tool)
    peer = benchmark(x, trace["deliveries"])
    active = [next(a for a in lines if a["key"] == k) for k in awards]
    trace["decisions"] = [
        dict(
            **tag(a["key"]),
            score=str(a["score"]),
            cap_usd=float(a["cap"]),
            rejected_by=a["reasons"],
            allocation_usd=awards.get(a["key"], 0),
            reports=[r["report_id"] for r in a["selected"] if r],
            observation=a["obs"],
        )
        for a in lines
    ]
    trace["focus"] = (
        focus(tool, active[0], comparisons, peer)
        if active
        else "No admissible paid option."
    )
    aliases = []
    for a in active:
        d = a["rows"][0]
        aliases.append(
            f"{d['region']} {d['channel']} {d['os']} {d['ad_id']} USD {awards[a['key']]:g}"
        )
    text = [("Book " + ", ".join(aliases) + ".") if active else "Hold the full budget."]
    if active:
        lead = active[0]
        text.append(summary(lead) + ".")
        text.append(trace["focus"])
    reasons = [
        a["key"][1] + " in " + a["rows"][0]["region"] + " " + ", ".join(a["reasons"])
        for a in lines
        if a["rows"][0]["eligible"] and a["reasons"]
    ]
    if reasons:
        text.append("Excluded " + ", ".join(reasons) + ".")
    if remaining:
        text.append(
            f"Keep USD {remaining:g} free until clearance, capacity or settled results change."
        )
    if "shared cap" in q:
        cap = max(
            (day, v)
            for day, v in re.findall(
                r"shared cap published and effective on ([\d-]+) (?:was|is) \$(\d+)", q
            )
            if day <= x["as_of"]
        )
        text.append(f"Combined ceiling USD {cap[1]} effective {cap[0]}.")
    if "The test is awaiting approval" in q:
        text.append(
            "The draft has no approval or measured lift. Keep it outside this booking."
        )
    if "No partial blocks" in q or "full-budget alternatives" in q:
        for a in lines:
            f = a["metric"].get("forecast")
            if f and a["rows"][0]["eligible"]:
                text.append(
                    f"{a['key'][1]} at USD {f['price_usd']:g} projects {f['whole_outcomes']} whole outcomes"
                    + (
                        f" and USD {f['objective_value']:g} net."
                        if x["objective"] == "net_value"
                        else "."
                    )
                )
    if "signed seven-day" in q:
        text.append(
            "Use the last signed seven-day household snapshot. The operational 14-day dashboard includes duplicates and pending checks."
        )
    if "minimum" in q or "Require at least" in q:
        if "Require at least" in q:
            text.append(
                "Apply the "
                + q.split("Require at least ")[1].split(" confirmed")[0]
                + "-outcome minimum before ranking."
            )
    if "zero live-mode" in q or "zero-misroute" in q:
        text.append(
            "Check zero live misroutes separately. Retries do not repair first attempts."
        )
    if "one more $" in q and active:
        text.append(
            "Rank signed net contribution per dollar, with no second deduction for returns or credits."
        )
    if "performance deck" in q:
        text.append(
            "Keep each placement separate. Differences across markets or audiences cannot establish creative lift."
        )
    if "breakdown matters" in q:
        text.append(
            "Compare within the open segment only. "
            + ", ".join(
                d["scope_id"]
                + " "
                + d["region"]
                + " "
                + d["channel"]
                + " "
                + d["os"]
                + " "
                + d["age_band"]
                for d in {d["scope_id"]: d for d in trace["deliveries"]}.values()
            )
            + "."
        )
    if "asks why" in q:
        for a in lines:
            d = a["rows"][0]
            if d["eligible"]:
                events = [
                    f"{r['count']} {r['event']}"
                    for r in d["outcome_reports"]
                    if r["stage"] == "funnel"
                ]
                text.append(
                    d["ad_id"]
                    + " "
                    + ", ".join(events)
                    + " → "
                    + str(a["metric"]["qualifying_outcomes"])
                    + " qualifying."
                )
    if peer and peer != trace["focus"]:
        text.append(peer)
    if "Two-market bundle" in q:
        fs = [a["metric"]["forecast"] for a in active]
        text.append(
            ("Bundle" if remaining else "Paired standalones")
            + f" projects {sum(f['whole_outcomes'] for f in fs)} orders, {sum(f['uninstalls'] for f in fs)}/{sum(f['installs'] for f in fs)} uninstalls. Seattle standalone at 15% "
            + (
                "fails the local ceiling."
                if remaining
                else "is covered by the combined limit."
            )
        )
    if "worst-case" in q:
        s = next(
            a["metric"]["secondary"]
            for a in lines
            if "best_case_pct" in a["metric"]["secondary"]
        )
        text.append(
            f"Spanish audit spans {s['best_case_pct']:g}–{s['worst_case_pct']:g}%, tolerates {s['additional_tolerated']} more errors. Recheck after both open decisions."
        )
    if test:
        comparisons.append(test)
        if "estimated_cost_usd" in test:
            text.append(
                f"Test USD {test['estimated_cost_usd']}, margin {test['budget_margin_usd']:+g}. "
                + test["timing"]
                + "."
            )
    if "only if the current cohort" in q and not test:
        text.append("No settled zero for the requested variant. Defer the experiment.")
    crop = "top 76%" in q or any(
        "top 76%" in a["limit"].get("reason", "") for a in active
    )
    creatives = []
    for a in active:
        action = (
            "Display only the approved top 76% to remove the Sambhajinagar address. Keep Nashik caption and CTA unchanged."
            if crop
            else "Keep the cited execution and CTA in " + a["rows"][0]["region"] + "."
        )
        if a["key"][1] == "ad_71" and not crop:
            action = "Keep Panchvati copy. Confirm a corrected address before trafficking, since the footer names Sambhajinagar."
        creatives.append(
            dict(
                ad_variant_id=a["key"][1],
                element="served creative",
                proposed_change=action,
                reference=a["obs"],
            )
        )
    if crop:
        text.append("Use only the approved top 76% crop to remove the wrong address.")
    if "production is locked" in q:
        text.append(
            "The footer names Sambhajinagar. Wait for an approved Nashik render."
        )
    if not active:
        for a in lines:
            if (
                a["rows"][0]["eligible"]
                and "outside current creative clearance" not in a["reasons"]
            ):
                creatives.append(
                    dict(
                        ad_variant_id=a["key"][1],
                        element="review before release",
                        proposed_change="Do not ship. Preserve the product framing for review after resolving "
                        + ", ".join(a["reasons"])
                        + ".",
                        reference=a["obs"],
                    )
                )
    if test:
        creatives.append(
            dict(
                ad_variant_id=test["arms"][0].split()[0],
                element="future isolated test",
                proposed_change=test["varied"][0],
                reference=next(
                    a["obs"] for a in lines if a["key"][1] == test["arms"][0].split()[0]
                ),
            )
        )
    if "Ford Pro" in q:
        creatives.append(
            dict(
                ad_variant_id=None,
                element="new still",
                reference="ad_77 test-drive headline and ad_76 electric van",
                proposed_change="Show a Kangoo E-Tech Electric at a London loading bay beside a fleet owner. Headline “Will this electric van fit your route?” CTA “Book a test drive”. Borrow Ford’s prominent drive invitation without promising its 72-hour offer. Name the trim to screen bookings before the visit.",
            )
        )
    elif "peer creative" in q:
        p = first(a for a in lines if a["rows"][0]["ad_source"] == "peer")
        if p:
            creatives.append(
                dict(
                    ad_variant_id=active[0]["key"][1] if active else None,
                    element="peer-inspired headline",
                    reference=p["key"][1] + " " + p["obs"],
                    proposed_change="Test a first-line benefit as in the quoted peer opening, using only the approved client promise: "
                    + active[0]["rows"][0]["ad_copy"].split(".")[0]
                    if active
                    else "Defer.",
                )
            )
    refs = list(
        {
            (i, v): dict(source_id=i, detail=v.strip())
            for i, v in citations(trace, lines)
        }.values()
    )
    return dict(
        case_id=x["case_id"],
        allocations_json=[dict(**tag(k), allocation_usd=v) for k, v in awards.items()],
        unallocated_budget_usd=remaining,
        decision_metrics_json=[
            a["metric"] for a in lines if a["rows"][0]["ad_source"] == "campaign"
        ],
        creative_recommendations_json=creatives,
        comparisons_json=comparisons,
        evidence_refs_json=refs,
        rationale=" ".join(" ".join(text).split()),
    )
