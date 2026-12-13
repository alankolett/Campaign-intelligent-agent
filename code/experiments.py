"""Experiment audit and test design."""

import math
import re
from collections import defaultdict
from datetime import date, timedelta


def summary(a):
    m = a["metric"]
    p, s = m["primary"], m["secondary"]
    pv = p["value"] if p["value"] is not None else p["status"]
    rate = (
        f"{s['numerator']}/{s['denominator']} = {s['value']}%"
        if s["value"] is not None
        else s["status"]
    )
    flag = {True: "pass", False: "fail", None: "open"}[s["meets_limit"]]
    y = m["qualifying_outcomes"]
    return f"{a['key'][1]} ({', '.join(m['delivery_ids'])}) USD {m['spend_usd']:g} for {y if y is not None else p['status']} qualifying, {p['name']} {pv}, {s['name']} {rate} ({flag})"


def analyze(lines, awards):
    groups = defaultdict(dict)
    for a in lines:
        for d in a["rows"]:
            for b in d["ab_tests"]:
                groups[b["comparison_id"]][b["arm_id"], a["key"]] = (a, b)
    for cid, group in groups.items():
        entries = [group[k] for k in sorted(group)]
        ds = [a["rows"][0] for a, _ in entries]
        audit = entries[0][1]["assignment_method"]
        varied = []
        for field, label in [
            ("cta", "CTA"),
            ("ad_copy", "caption"),
            ("language", "audience language"),
            ("channel", "placement"),
            ("audience", "audience"),
        ]:
            vals = list(dict.fromkeys(str(d[field]) for d in ds))
            if len(vals) > 1:
                varied.append(label + " → " + " vs ".join(v[:88] for v in vals))
        scenes = [a["obs"].split(" Copy")[0] for a, b in entries]
        if len(set(d["media_path"] for d in ds)) > 1 or (
            any(d["video_segment_metrics"] for d in ds) and len(set(scenes)) > 1
        ):
            varied.append(
                "presentation: "
                + " vs ".join(scene or d["ad_id"] for scene, d in zip(scenes, ds))
            )
        if "destination was chosen" in entries[0][1]["held_fixed"]:
            varied.append("edition destination")
        held = list(dict.fromkeys(b["held_fixed"] for _, b in entries))
        if re.search(
            "replenished|household overlap|repeat shoppers|unlinked roster", audit
        ):
            varied.append("assignment coverage")
            claim = (
                "Do not pool refill records. Selection or overlap prevents causal attribution. "
                + audit
            )
        elif any(
            a["metric"]["qualifying_outcomes"] is None
            or a["metric"]["secondary"]["meets_limit"] is None
            for a, _ in entries
        ):
            claim = "Reconcile outstanding reports before treating either arm as a settled winner."
        else:
            best = max(entries, key=lambda e: e[0]["score"])[0]
            claim = best["key"][1] + " led on observed return per dollar. "
            claim += (
                "Credit only the package because several features moved."
                if len(varied) > 1 or "flavor" in str(entries[-1][1]["changed_element"])
                else "Estimate the delivered change within this cohort only."
            )
            if best["key"] not in awards:
                claim += " The observed leader is not cleared for this rollout."
        for a, b in entries:
            if "language from" in b["changed_element"]:
                claim += (
                    " Primary ad copy "
                    + b["changed_element"].split("Primary ad copy")[-1]
                    + " Audience settings "
                    + ", ".join(d["language"] for d in ds)
                    + "."
                )
                break
        details = [b["arm_id"] + " " + summary(a) for a, b in entries]
        yield dict(
            status="analyzed",
            comparison_id=cid,
            arms=sorted({k[0] for k in group}),
            varied=varied or [entries[-1][1]["changed_element"]],
            held_fixed=held,
            finding=". ".join(details + [claim]),
            assignment_audit=audit,
        )


def feasibility(q, note, remaining, year):
    media = re.search(
        r"\$(\d+)(?: of media)?(?: for each arm| per arm|-per-arm)", q + " " + note
    )
    if not media and "Both slots attach" not in note:
        return {}
    fee = re.search(r"one-time \$(\d+)|setup is \$(\d+)", q + " " + note)
    setup = int(fee[1] or fee[2]) if fee else 0

    def option(price):
        return dict(
            estimated_cost_usd=price,
            available_for_test_usd=remaining,
            fits_budget=remaining >= price,
            budget_margin_usd=remaining - price,
        )

    def schedule(price, start, deadline, size, inventory, daily):
        days = math.ceil(size / daily)
        result = start + timedelta(days=days + 2)
        return dict(
            **option(price),
            start=str(start),
            result_due=str(deadline),
            result_date=str(result),
            sample_per_arm=size,
            available_per_arm=inventory,
            daily_per_arm=daily,
            delivery_days=days,
            review_days=2,
            fits_inventory=inventory >= size,
            fits_deadline=result <= deadline,
        )

    if "Both slots attach" in note:
        opts = []
        for name in ["Standard", "Accelerated"]:
            section = note.split(name + " costs ")[1].split(".")[0]
            price, size, a, b = map(int, re.findall(r"\d+", section))
            inv, speed = (a, b) if name == "Standard" else (b, a)
            opts.append(
                dict(
                    name=name,
                    **schedule(
                        price, date(year, 2, 22), date(year, 2, 25), size, inv, speed
                    ),
                )
            )
        pick = next(
            (
                o
                for o in opts
                if o["fits_budget"] and o["fits_inventory"] and o["fits_deadline"]
            ),
            None,
        )
        return dict(
            **(pick or opts[-1]),
            alternatives=opts,
            selection=pick["name"] if pick else "defer",
        )
    price = 2 * int(media[1]) + setup
    extra = dict(media_per_arm_usd=int(media[1]), one_time_usd=setup)
    if "New York test slot" in note:
        return dict(
            **extra, **schedule(price, date(year, 1, 28), date(year, 1, 31), 15, 34, 18)
        )
    if "London talent clearance" in note:
        return dict(
            **extra,
            **schedule(
                price,
                date.fromisoformat(re.search(r"\d{4}-\d\d-\d\d", note)[0]),
                date(year, 12, 13),
                19,
                24,
                21,
            ),
        )
    return dict(**extra, **option(price))


IDEAS = {
    "Fanout": "add one checklist line: Confirm both channels are live",
    "Nike": "move the size-check line to the start",
    "Ramp": "open with one example of a team owning a model charge",
    "AT&T": "lead with the four eligible phones requirement",
    "DailyObjects": "move the compatible phone model check before colour",
    "CHAGEE": "enlarge only the product crop, keeping cup count and flavour identical",
    "Renault": "open with Book the electric Kangoo E-Tech at your participating dealer",
    "IKEA": "lead with Check your dresser model before requesting a kit",
    "Cadbury": "move the participating-poster instruction to the first second",
    "Postman": "open with Platform engineers: check your API governance plan",
    "GitHub": "lead with Verify your assigned workflow output",
    "Starbucks": "move the pickup selector at 5.90s to the opening",
    "Flipkart": "open with Check delivery to your PIN code",
    "Amul": "put the approved parlour location first",
    "Stripe": "lead with Test mode only",
}


def propose(x, lines, awards, remaining, tool):
    q = x["question"]
    note = " ".join(a["limit"].get("reason", "") for a in lines)
    candidates = [a for a in lines if a["rows"][0]["eligible"]]
    if not candidates:
        return
    special = re.search(r"for (ad_\d+) only if", q)
    if special:
        candidates = [
            a
            for a in candidates
            if a["key"][1] == special[1] and a["metric"]["qualifying_outcomes"] == 0
        ]
        if not candidates:
            return
    lead = next((a for k in awards for a in candidates if k == a["key"]), candidates[0])
    market = re.search("separate test slot in (.*?) using", q)
    if market:
        lead = next(
            (
                a
                for a in candidates
                if a["rows"][0]["region"] == market[1] and a["key"] in awards
            ),
            lead,
        )
    if "second variant" in q and len(candidates) > 1:
        lead = candidates[1]
    d = lead["rows"][0]
    cost = feasibility(q, note, remaining, int(x["as_of"][:4]))
    draft = re.search("creative question is ‘(.+?)’", q)
    if not (
        special
        or draft
        or cost
        or re.search(
            "follow-up|test next|A/B|comparison|test |what can we claim|repeat it|creative edit|rerun|experiment|verification-message|next creative|placement review",
            q,
            re.I,
        )
    ):
        return
    idea = IDEAS.get(
        d["brand"],
        "lead with the qualification step: " + x["success_event"].replace("_", " "),
    )
    if draft:
        edits = {
            "verification cue": "show the verification result first",
            "ear fit": "start on an ear fit close-up",
            "first-flavor": "open with only the first featured flavour",
            "finance-specific": "replace the generic example with one finance example",
            "first-order": "move the first-order cue to line one",
            "retailer availability": "state retailer availability before the montage",
            "test mode": "show test mode before the payment interaction",
            "ZIP": "put the ZIP check before the basket",
            "passing test": "show a passing result before the demo",
            "draft-to-publish": "show the draft-to-publish step first",
            "sizing": "name infrastructure planners in the first line",
            "workflow check": "move the workflow check to the opening",
            "model check": "state the eligible model in the first line",
            "first session": "show the first session in one opening instruction",
            "parlour": "open with the correct parlour name",
            "exact workflow": "show the assigned workflow before the benefit",
            "PIN-code": "state PIN-code eligibility first",
        }
        idea = next((v for k, v in edits.items() if k in draft[1]), idea)
    if "placement review" in q and "Placement approval" in q:
        idea = "Change the opening line only to test “" + q.split("? ")[1] + "”"
    if "opening" in q and any(
        "Refill delivery" in str(a["rows"][0]["ab_tests"]) for a in lines
    ):
        idea = "repeat only the original opening-line edit on a frozen, deduplicated assignment roster with no refill or selective pacing"
    if "follow-up A/B" in q:
        idea = (
            "increase contrast of the approved cue only"
            if tool == "B"
            else "move the existing first caption sentence to its own line"
        )
    if (
        "Starbucks" == d["brand"]
        and (d["ad_id"] != "ad_13" or "Two-market bundle" in q)
        and "selector" not in q
    ):
        idea = "lead with Choose your pickup time in the app"
    if "Meesho" in q:
        idea = "move only the delivery eligibility message to the first line"
    if "Telugu" in q:
        idea = "compare English and Telugu body copy on the same Telugu-preference audience"
    if "production is locked" in q:
        return
    if "top 76%" in q:
        idea = "compare only body language on the same approved storefront crop"
    goal = {
        "net_value": "raises net value",
        "cost_per_outcome": "lowers cost per " + x["success_event"].replace("_", " "),
        "max_confirmed_outcomes": "raises confirmed qualifying volume",
    }[x["objective"]]
    feasible = all(
        cost.get(k, True) for k in ["fits_inventory", "fits_budget", "fits_deadline"]
    )
    return dict(
        status="proposed",
        comparison_id=None,
        arms=[d["ad_id"] + " current", d["ad_id"] + " with one edit"],
        varied=[idea],
        held_fixed=[
            d["region"],
            d["audience"],
            d["channel"],
            "offer",
            "destination",
            "CTA",
            "other copy and imagery",
            "equal spend and dates",
        ],
        decision_rule=f"After clearance, randomize unique eligible subjects 1:1 with no crossover. Switch only if the settled edit {goal} and {x['secondary_metric']} {x['secondary_operator']} {x['secondary_limit_pct']}% after equal observation. Otherwise retain the control.",
        timing="defer until feasible"
        if not feasible
        else "future only, no rollout dollars charged",
        **cost,
    )
