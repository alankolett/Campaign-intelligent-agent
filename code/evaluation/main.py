"""Independent read-back checks. No imports from allocation or experiment logic."""

import csv
import hashlib
import json
import math
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal as D

from tools_sql import DATA


def pair(m):
    return m["scope"]["scope_id"], m["ad_variant_id"]


def dollars(x):
    return D(str(x))


def equal(a, b):
    return (
        a == b
        or a is not None
        and b is not None
        and abs(float(a) - float(b)) < 0.000051
    )


def unpack(row):
    return {k: json.loads(v) if k.endswith("_json") else v for k, v in row.items()}


class Judge:
    def __init__(self):
        self.db = sqlite3.connect(":memory:", uri=True)
        self.db.row_factory = sqlite3.Row
        for i, f in enumerate(DATA.glob("*.sqlite")):
            self.db.execute(f"attach ? as src{i}", (f.as_uri() + "?mode=ro",))
        self.db.execute("pragma query_only=on")

    def get(self, sql, *args):
        return [dict(z) for z in self.db.execute(sql, args)]

    def audit(self, x, t, y):
        errors = []

        def check(ok, msg):
            if not ok:
                errors.append(msg)

        cutoff = x["as_of"]
        question = x["question"]
        budget = D(x["budget_usd"])
        limit = D(x["secondary_limit_pct"])
        rem = dollars(y["unallocated_budget_usd"])
        check(
            t["request"] == x
            and x["campaign_id"] in t["brief"]["body"]
            and t["brief"]["body"]
            == (DATA / "campaign_briefs" / t["brief"]["path"]).read_text(),
            "retrieve the matching brief and request",
        )
        check(
            t["inference"]["messages"][-1]["content"] == question
            and t["inference"]["tool"] in list("ABCDE"),
            "model routing input or response missing",
        )
        for k, v in y.items():
            if k.endswith("_json"):
                check(
                    type(v) == list and all(isinstance(r, dict) for r in v),
                    k + " must be object array",
                )
        refs = {r["source_id"] for r in y["evidence_refs_json"] if r["detail"]}
        metrics = {pair(m): m for m in y["decision_metrics_json"]}
        paid = {pair(m): dollars(m["allocation_usd"]) for m in y["allocations_json"]}
        check(
            len(paid) == len(y["allocations_json"])
            and all(v > 0 and v == v.quantize(D(".01")) for v in paid.values()),
            "merge duplicate bookings and use positive cents",
        )
        check(
            sum(paid.values()) + rem == budget and rem >= 0,
            "reconcile spend and reserve",
        )
        check(paid.keys() <= metrics.keys(), "missing booked metrics")
        rows = self.get(
            "select * from delivery_report join case_scopes using(scope_id) join ads using(ad_id) where case_id=? and delivery_date<=?",
            x["case_id"],
            cutoff,
        )
        trace_ids = {d["delivery_id"] for d in t["deliveries"]}
        check({d["delivery_id"] for d in rows} <= trace_ids, "missing case delivery")
        for d in t["deliveries"]:
            check(
                d["delivery_date"] <= cutoff
                and (
                    d["case_id"] == x["case_id"]
                    or d["ad_source"] == "peer"
                    and d["campaign_id"] == x["campaign_id"]
                ),
                "wrong scope or future delivery " + d["delivery_id"],
            )
            for table in [
                "outcome_reports",
                "secondary_reports",
                "limits",
                "ab_tests",
                "video_segment_metrics",
            ]:
                check(
                    all(
                        r["reported_on"] <= cutoff
                        and r.get("effective_on", cutoff) <= cutoff
                        for r in d[table]
                    ),
                    "future record " + d["delivery_id"] + " " + table,
                )
        groups = defaultdict(list)
        for d in rows:
            if d["ad_source"] == "campaign":
                groups[d["scope_id"], d["ad_id"]].append(d)
        check(metrics.keys() == groups.keys(), "wrong ad/scope metrics coverage")
        checks = {}
        scores = {}
        room = {}
        quotes = []
        arms = defaultdict(set)
        for k, ds in groups.items():
            if k not in metrics:
                continue
            m = metrics[k]
            prefix = "/".join(k) + " "
            d = ds[0]
            check(
                set(m["delivery_ids"]) == {z["delivery_id"] for z in ds},
                prefix + "verify pooled delivery IDs",
            )
            check(set(k) <= refs, prefix + "cite scope and ad")
            cap = budget if d["max_spend_usd"] is None else dollars(d["max_spend_usd"])
            room[k[0]] = cap
            limits = self.get(
                "select * from ad_limits where scope_id=? and ad_id=?", *k
            )
            l = max(
                (
                    r
                    for r in limits
                    if max(r["reported_on"], r["effective_on"]) <= cutoff
                ),
                key=lambda r: (
                    r["effective_on"],
                    r["reported_on"],
                    int(r["limit_id"].split("_")[-1]),
                ),
                default={},
            )
            if l:
                check(l["limit_id"] in refs, prefix + "cite active authorization")
                cap = min(cap, dollars(l["max_spend_usd"]))
                quotes.append(l["reason"])
            allowed = bool(
                d["eligible"]
                and d["campaign_id"] == x["campaign_id"]
                and cap > 0
                and l.get("remaining_capacity") != 0
            )
            ns = []
            dens = []
            counts = []
            for z in ds:
                did = z["delivery_id"]
                check(did in refs, prefix + "cite " + did)
                for b in self.get(
                    "select * from ab_tests where delivery_id=? and reported_on<=?",
                    did,
                    cutoff,
                ):
                    arms[b["comparison_id"]].add((b["arm_id"], did))
                outcomes = self.get(
                    "select * from outcome_reports where delivery_id=? and reported_on<=? and stage='outcome' and event=? and coalesce(measurement_definition,'') not like 'Operational dashboard%'",
                    did,
                    cutoff,
                    x["success_event"],
                )
                sides = self.get(
                    "select * from secondary_reports where delivery_id=? and reported_on<=? and metric=?",
                    did,
                    cutoff,
                    x["secondary_metric"],
                )
                latest = lambda seq: max(
                    seq,
                    key=lambda r: (
                        r["reported_on"],
                        int(r["report_id"].split("_")[-1]),
                    ),
                    default={},
                )
                o = latest(outcomes)
                s = latest(sides)
                for r in (s, o):
                    if r:
                        check(r["report_id"] in refs, prefix + "cite " + r["report_id"])
                counts.append(o.get("count"))
                ns.append(s.get("numerator"))
                dens.append(s.get("denominator"))
            total = lambda seq: None if None in seq else sum(seq)
            n, den, count = map(total, (ns, dens, counts))
            spend = sum(dollars(z["spend_usd"]) for z in ds)
            check(
                m["qualifying_outcomes"] == count and equal(m["spend_usd"], spend),
                prefix + "rebuild qualified counts or spend",
            )
            rate = D(n) * 100 / den if den and n is not None else None
            passes = (
                None
                if rate is None
                else (
                    rate <= limit if x["secondary_operator"] == "<=" else rate >= limit
                )
            )
            side = m["secondary"]
            if "worst-case" in question and n is None and den:
                lower = int(question.split("handoff records ")[1].split()[0])
                passes = lower + 2 <= limit
                check(
                    side.get("worst_case_pct") == lower + 2
                    and side.get("best_case_pct") == lower,
                    prefix + "bound unresolved cases",
                )
            check(
                side["meets_limit"] == passes
                and equal(side["value"], rate)
                and side["numerator"] == n
                and side["denominator"] == den
                and side["operator"] == x["secondary_operator"]
                and side["limit"] == limit
                and side["name"] == x["secondary_metric"],
                prefix + "recompute audit ratio and threshold",
            )
            check(
                side["status"]
                == (
                    "confirmed"
                    if rate is not None
                    else "partial_window"
                    if "worst-case" in question and den
                    else "pending"
                    if s and n is None
                    else "unavailable"
                ),
                prefix + "check audit status",
            )
            obj = x["objective"]
            value = None
            per = D(x["outcome_value_usd"] or "0")
            if "Contribution is $" in l.get("reason", ""):
                per = D(l["reason"].split("Contribution is $")[1].split()[0])
            if "per qualifying unit for" in question and "for " + k[1] in question:
                per = D(question.split("for " + k[1])[0].rsplit("$", 1)[1].split()[0])
            per -= D(x["incentive_cost_usd"] or "0")
            if count is not None:
                if obj == "net_value":
                    value = per * count - spend
                elif obj == "max_confirmed_outcomes":
                    value = count
                elif count:
                    value = spend / count
            check(
                m["primary"]["name"] == obj and equal(m["primary"]["value"], value),
                prefix + "recompute " + obj,
            )
            check(
                m["primary"]["status"]
                == (
                    "confirmed"
                    if value is not None
                    else "pending"
                    if count is None and o
                    else "unavailable"
                ),
                prefix + "check primary status",
            )
            allowed = allowed and passes and bool(count)
            if "Require at least" in question and "confirmed outcomes" in question:
                allowed = allowed and count >= int(
                    question.split("Require at least ")[1].split()[0]
                )
            utility = D(count or 0) / spend if spend else D(0)
            if obj == "net_value":
                utility = utility * per - 1
            if (
                "No partial blocks" in question
                or "full-budget alternatives" in question
            ) and allowed:
                projected = int(cap * (count or 0) / spend)
                utility = projected if obj != "net_value" else per * projected - cap
                check(
                    m.get("forecast", {}).get("whole_outcomes") == projected,
                    prefix + "floor the forecast",
                )
                if k in paid:
                    check(paid[k] == cap, prefix + "book the entire block")
            if k in paid:
                check(
                    allowed and paid[k] <= cap and utility > 0,
                    prefix + "ineligible, nonpositive or over cap",
                )
            checks[k] = allowed and utility > 0
            scores[k] = (utility, cap)
        for scope, maximum in room.items():
            check(
                sum(v for k, v in paid.items() if k[0] == scope) <= maximum,
                scope + " exceeds aggregate market cap",
            )
        shared = [
            D(v)
            for when, v in re.findall(
                r"effective on (\d{4}-\d\d-\d\d) (?:was|is) \$(\d+)", question
            )
            if when <= cutoff
        ]
        ceiling = min(budget, shared[-1]) if shared else budget
        check(sum(paid.values()) <= ceiling, "enforce shared cap")
        if "Two-market bundle" in question:
            local = "in every funded market" in question
            fs = [metrics[k]["forecast"] for k in paid]
            check(
                sum(v["whole_outcomes"] for v in fs) == (17 if local else 20)
                and sum(v["uninstalls"] for v in fs) * 100
                <= limit * sum(v["installs"] for v in fs)
                and (not local or all(v["market_pct"] <= 12 for v in fs)),
                "compare standalone pair to overlapping bundle",
            )
        elif not (
            "Placement approval requires" in question
            or "production is locked" in question
            or any(re.search("trafficking|placement sign-off", z) for z in quotes)
        ):
            # Audit marginal utility by trying an exchange for each displaced dollar.
            for k, (u, c) in scores.items():
                if not checks[k] or paid.get(k, 0) >= c:
                    continue
                room_left = room[k[0]] - sum(v for j, v in paid.items() if j[0] == k[0])
                single = (
                    "one more $" in question
                    or "No partial blocks" in question
                    or "full-budget alternatives" in question
                )
                if not single:
                    check(
                        sum(paid.values()) == ceiling or room_left <= 0,
                        "unfilled feasible line " + str(k),
                    )
                for j in paid:
                    if single or room_left > 0 or j[0] == k[0]:
                        check(
                            u <= scores[j][0],
                            str(k) + " has higher marginal return than " + str(j),
                        )
        analyzed = {
            b["comparison_id"]: b
            for b in y["comparisons_json"]
            if b["status"] == "analyzed"
        }
        for cid, pairs in arms.items():
            check(
                cid in analyzed
                and all(
                    arm in analyzed[cid]["arms"] and did in analyzed[cid]["finding"]
                    for arm, did in pairs
                ),
                cid + " missing arm or delivery",
            )
        for b in y["comparisons_json"]:
            check(
                all(
                    b[k] and all(isinstance(z, str) for z in b[k])
                    for k in ("arms", "varied", "held_fixed")
                ),
                "specify test variables",
            )
            if b["status"] == "proposed":
                check(
                    x["secondary_metric"] in b["decision_rule"] and len(b["arms"]) == 2,
                    "specify protected metric and two arms",
                )
                if "estimated_cost_usd" in b:
                    cost = b["estimated_cost_usd"]
                    if "media_per_arm_usd" in b:
                        check(
                            cost == 2 * b["media_per_arm_usd"] + b["one_time_usd"],
                            "reprice both arms and fee",
                        )
                    check(
                        b["available_for_test_usd"] == rem
                        and b["fits_budget"] == (cost <= rem),
                        "price against post-rollout balance",
                    )
                    for z in b.get("alternatives", [b]):
                        if "fits_deadline" in z:
                            result = date.fromisoformat(z["start"]) + timedelta(
                                days=math.ceil(z["sample_per_arm"] / z["daily_per_arm"])
                                + z["review_days"]
                            )
                            check(
                                str(result) == z["result_date"]
                                and (str(result) <= z["result_due"])
                                == z["fits_deadline"]
                                and (z["sample_per_arm"] <= z["available_per_arm"])
                                == z["fits_inventory"],
                                "recheck sample throughput, inventory and review days",
                            )
        for d in t["deliveries"]:
            if d["video_segment_metrics"]:
                start = (
                    min(v["segment_start_ms"] for v in d["video_segment_metrics"])
                    / 1000
                )
                stop = (
                    max(v["segment_end_ms"] for v in d["video_segment_metrics"]) / 1000
                )
                for dec in t["decisions"]:
                    if pair(dec) == (d["scope_id"], d["ad_id"]):
                        match = re.search(r"\)s\. ([0-9.]+)s", dec["observation"])
                        if match:
                            check(
                                start <= float(match[1]) < stop,
                                "timestamp beyond playback for " + d["delivery_id"],
                            )
        if "follow-up A/B" in question or "separate test slot" in question:
            check(
                any(b["status"] == "proposed" for b in y["comparisons_json"]),
                "missing follow-up comparison",
            )
        for c in y["creative_recommendations_json"]:
            if c["ad_variant_id"] and c["element"] == "served creative":
                check(
                    any(
                        r["source_id"] == c["ad_variant_id"]
                        and r["detail"] == c["reference"]
                        for r in y["evidence_refs_json"]
                    ),
                    "creative reference diverged from ad observation",
                )
            check(
                c["reference"]
                and (not c["ad_variant_id"] or c["ad_variant_id"] in refs),
                "cite proposed creative",
            )
        return errors


def evaluate(batch, folder, output, sample):
    judge = Judge()
    assert b"\r" not in output.read_bytes()
    with output.open(encoding="utf8", newline="") as f:
        reader = csv.DictReader(f)
        assert reader.fieldnames == (DATA / "output.csv").read_text().strip().split(",")
        rows = list(reader)
    assert [r["case_id"] for r in rows] == [x["case_id"] for x in batch]
    if sample:
        with (DATA / "sample_output.csv").open() as f:
            gold = {r["case_id"]: unpack(r) for r in csv.DictReader(f)}
    table = []
    failed = []
    tokens = Counter()
    calls = set()
    routes = Counter()
    with (folder / "traces.jsonl").open() as log:
        for i, (x, r, line) in enumerate(zip(batch, rows, log, strict=True), 1):
            y = unpack(r)
            t = json.loads(line)
            errors = judge.audit(x, t, y)
            if sample:
                awards = lambda row: {
                    pair(m): m["allocation_usd"] for m in row["allocations_json"]
                }
                if awards(y) != awards(gold[x["case_id"]]):
                    errors.append("worked allocation mismatch")
            call = t["inference"]
            calls.add(call["call_id"])
            tokens.update(call["usage"])
            routes.update([call["tool"]])
            if errors:
                failed.append((x["case_id"], errors))
            result = "FAIL" if errors else "PASS"
            money = (
                ", ".join(
                    m["ad_variant_id"]
                    + " / "
                    + m["scope"]["scope_id"]
                    + " USD "
                    + str(m["allocation_usd"])
                    for m in y["allocations_json"]
                )
                or "hold"
            )
            reason = (
                " • ".join(errors)
                if errors
                else f"{len(t['deliveries'])} deliveries by {x['as_of']}, {len(y['comparisons_json'])} comparisons, {x['objective']} and {x['secondary_metric']} {x['secondary_operator']} {x['secondary_limit_pct']}% checked. {money}, reserve {y['unallocated_budget_usd']}."
            )
            table.append(f"| {x['case_id']} | {result} | {i} | {reason} |")
    assert len(calls) == len(batch)
    print("Evaluated", len(batch), "failures", len(failed), failed[:8], routes)
    (folder / "evaluation.md").write_text(
        f"""# Campaign review

{len(batch) - len(failed)} of {len(batch)} passed automated checks. See the indicated line of traces.jsonl for retrieval, model response and decisions. A pass covers the checks implemented in evaluation/main.py. Human review is still needed for visual meaning, causality, and clarity. Numeric exchange tests exclude placements governed by creative restrictions. Each request is independent.

| Request | Verdict | Trace line | Checks and decision |
|---|---|---:|---|
"""
        + "\n".join(table)
        + "\n"
    )
    n = len(batch)
    (folder / "usage_report.md").write_text(f"""# Local inference ledger

Run producing output.csv SHA-256 {hashlib.sha256(output.read_bytes()).hexdigest()}

| Provider | Model | Calls | Input tokens | Output tokens | Total | Tokens per request | API cost | Cost per request |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Local CPU via llama.cpp | Qwen2.5-0.5B-Instruct Q4_K_M | {n} | {tokens["prompt_tokens"]} | {tokens["completion_tokens"]} | {tokens["total_tokens"]} | {tokens["total_tokens"] / n:.3f} | USD 0 | USD 0 |

Overall totals equal this single model row. Each request generated one constrained tool choice. Counts come from the inference usage objects in traces.jsonl, including chat formatting. Local weights incur no provider API fee. Electricity and computer time are unpriced. Development assistant activity and sample runs are separate from scored inference.
""")
    if failed:
        raise SystemExit("Inspect evaluation.md before packaging")
