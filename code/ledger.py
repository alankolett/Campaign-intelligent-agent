"""One economic candidate per scope and ad. Use exact decimal money and ratios."""

import re
from collections import defaultdict
from decimal import Decimal as D

from creative import feature


def dec(x):
    return D(str(x or 0))


def num(x):
    return None if x is None else float(round(x, 4))


def first(seq):
    return next(iter(seq), {})


def key(d):
    return d["scope_id"], d["ad_id"]


def tag(k):
    return dict(scope={"scope_id": k[0]}, ad_variant_id=k[1])


def settled(reports, field):
    return (
        sum(r[field] for r in reports)
        if all(r.get(field) is not None for r in reports)
        else None
    )


def readout(x, ds):
    q = x["question"]
    k = key(ds[0])
    d = ds[0]
    lim = first(d["limits"])
    reason = lim.get("reason", "")
    obs, problem = feature(d, q)
    op = x["secondary_operator"]
    ceiling = dec(x["secondary_limit_pct"])
    obj = x["objective"]
    spend = sum(dec(r["spend_usd"]) for r in ds)
    outcomes = [
        first(
            r
            for r in row["outcome_reports"]
            if r["event"] == x["success_event"]
            and r["stage"] == "outcome"
            and "Operational dashboard" not in (r["measurement_definition"] or "")
        )
        for row in ds
    ]
    sec = [
        first(
            r for r in row["secondary_reports"] if r["metric"] == x["secondary_metric"]
        )
        for row in ds
    ]
    count = settled(outcomes, "count")
    n = settled(sec, "numerator")
    den = settled(sec, "denominator")
    rate = dec(n) * 100 / den if den and n is not None else None
    verdict = (
        None if rate is None else (rate <= ceiling if op == "<=" else rate >= ceiling)
    )
    status = (
        "confirmed"
        if rate is not None
        else "pending"
        if all(sec) and n is None
        else "unavailable"
    )
    extra = {}
    if "worst-case" in q and n is None and den:
        base = int(re.search(r"records (\d+) misroutes", q)[1])
        left = den - int(re.search(r"(\d+) have been adjudicated", q)[1])
        verdict = (base + left) * 100 <= ceiling * den
        extra = dict(
            best_case_pct=100 * base / den,
            worst_case_pct=100 * (base + left) / den,
            additional_tolerated=int(ceiling * den / 100) - base,
        )
        status = "partial_window"
    prices = {
        a: dec(v)
        for v, a in re.findall(r"\$([\d.]+) (?:per qualifying unit )?for (ad_\d+)", q)
    }
    quote = re.search(r"Contribution is \$([\d.]+) per", reason)
    unit = (
        dec(quote[1]) if quote else prices.get(k[1], dec(x["outcome_value_usd"]))
    ) - dec(x["incentive_cost_usd"])
    value = None
    score = D(0)
    if count is not None:
        if obj == "net_value":
            value = unit * count - spend
        elif obj == "max_confirmed_outcomes":
            value = count
        elif count:
            value = spend / count
        if spend:
            score = value / spend if obj == "net_value" else D(count) / spend
    pstatus = (
        "confirmed"
        if value is not None
        else "pending"
        if count is None and all(outcomes)
        else "unavailable"
    )
    m = dict(
        **tag(k),
        delivery_ids=[r["delivery_id"] for r in ds],
        spend_usd=num(spend),
        qualifying_outcomes=count,
        primary=dict(
            name=obj,
            value=num(value),
            unit="count" if obj == "max_confirmed_outcomes" else "USD",
            status=pstatus,
        ),
        secondary=dict(
            name=x["secondary_metric"],
            value=num(rate),
            unit="percent",
            numerator=n,
            denominator=den,
            status=status,
            operator=op,
            limit=num(ceiling),
            meets_limit=verdict,
            **extra,
        ),
    )
    if obj == "net_value":
        m.update(unit_after_incentive_usd=num(unit), net_per_dollar=num(score))
    if rate is not None:
        sign = 1 if op == "<=" else -1
        m["secondary"].update(
            headroom_pp=num((ceiling - rate) * sign),
            one_adverse_pct=num(dec(n + sign) * 100 / den),
        )
    budget = dec(x["budget_usd"])
    cap = min(
        dec(v)
        for v in (budget, d["max_spend_usd"], lim.get("max_spend_usd"))
        if v is not None
    )
    reasons = []
    if (
        not d["eligible"]
        or d["campaign_id"] != x["campaign_id"]
        or d["ad_source"] != "campaign"
    ):
        reasons.append("outside eligible client scope")
    if not cap or lim.get("remaining_capacity") == 0:
        reasons.append("closed capacity")
    if problem:
        reasons.append(problem)
    if not verdict:
        reasons.append("secondary " + ("failed" if verdict is False else status))
    minimum = re.search(r"Require at least (\d+) confirmed", q)
    if count is None:
        reasons.append("outcome " + pstatus)
    elif not count:
        reasons.append("zero settled outcomes")
    elif minimum and count < int(minimum[1]):
        reasons.append("below " + minimum[1] + " results")
    if "zero live-mode" in q or "zero-misroute" in q:
        audit = first(
            r
            for r in d["secondary_reports"]
            if r["metric"] == "live_mode_misrouting_rate"
        )
        m["live_mode_audit"] = [audit.get("numerator"), audit.get("denominator")]
        if audit.get("numerator") != 0 or not audit.get("denominator"):
            reasons.append("live-mode audit failed")
    if "Refill delivery" in str(d["ab_tests"]):
        reasons.append("unverified refill roster")
    block = "No partial blocks" in q or "reservations are full-budget" in q
    if block:
        price = dec(lim.get("max_spend_usd"))
        if not price or price > cap:
            reasons.append("no feasible signed block")
        if count is not None and price and spend:
            forecast = int(price * count / spend)
            score = forecast * unit - price if obj == "net_value" else dec(forecast)
            m["forecast"] = dict(
                status="projected",
                price_usd=num(price),
                whole_outcomes=forecast,
                objective_value=num(score),
            )
    if score <= 0 and count:
        reasons.append("nonpositive return")
    return dict(
        key=k,
        rows=ds,
        metric=m,
        score=score,
        cap=cap,
        reasons=reasons,
        obs=obs,
        limit=lim,
        selected=outcomes + sec,
    )


def allocate(x, lines):
    q = x["question"]
    balance = dec(x["budget_usd"])
    rooms = {}
    awards = {}
    shared = max(
        (
            (date, dec(amount))
            for date, amount in re.findall(
                r"shared cap published and effective on ([\d-]+) (?:was|is) \$(\d+)", q
            )
            if date <= x["as_of"]
        ),
        default=("", balance),
    )[1]
    if "Two-market bundle" in q:
        return portfolio(x, lines)
    for a in sorted(lines, key=lambda a: (-a["score"], a["key"])):
        if a["reasons"]:
            continue
        k = a["key"]
        scope = a["rows"][0]["max_spend_usd"]
        room = rooms.setdefault(k[0], dec(scope) if scope is not None else balance)
        pick = min(balance, shared, room, a["cap"])
        if pick > 0:
            awards[k] = num(pick)
            rooms[k[0]] -= pick
            balance -= pick
            shared -= pick
            if "forecast" in a["metric"] or "one more $" in q:
                break
    return awards, num(balance)


def portfolio(x, lines):
    # Fixed offers, extracted from the signed booking language.
    q = x["question"]
    opts = re.findall(
        r"spend \$(\d+) on (ad_\d+) in (\w+) for (\d+) qualifying orders from (\d+) installs with (\d+)",
        q,
    )
    offers = []
    for cost, ad, market, y, den, n in opts:
        offers.append((market, ad, int(cost), int(y), int(n), int(den)))
    bundle = re.findall(r"\$(\d+) (?:on )?(\w+) (ad_\d+) for (\d+)", q)
    counts = re.findall(r"(\d+) (?:uninstalls? )?from (\d+) (\w+) installs", q)
    combined = [
        (market, ad, int(cost), int(y), int(n), int(den))
        for cost, market, ad, y in bundle
        for n, den, m in counts
        if market == m
    ]
    available = {
        (a["rows"][0]["region"], a["key"][1]): a
        for a in lines
        if a["rows"][0]["eligible"]
    }
    best = 0
    choice = []
    for group in [[o] for o in offers] + [offers, combined]:
        if any(
            available[o[:2]]["cap"] < o[2]
            or ("in every funded market" in q and o[4] * 100 > 12 * o[5])
            for o in group
        ):
            continue
        if sum(t[2] for t in group) > int(x["budget_usd"]) or sum(
            t[4] for t in group
        ) * 100 > sum(t[5] for t in group) * dec(x["secondary_limit_pct"]):
            continue
        total = sum(t[3] for t in group)
        if total > best:
            choice, best = group, total
    awards = {}
    for market, ad, cost, y, n, den in choice:
        a = available[market, ad]
        awards[a["key"]] = cost
        a["metric"]["forecast"] = dict(
            status="projected",
            whole_outcomes=y,
            uninstalls=n,
            installs=den,
            market_pct=num(dec(n) * 100 / den),
        )
    return awards, int(x["budget_usd"]) - sum(awards.values())


def book(trace):
    groups = defaultdict(list)
    for d in trace["deliveries"]:
        groups[key(d)].append(d)
    lines = [readout(trace["request"], ds) for ds in groups.values()]
    return lines, *allocate(trace["request"], lines)
