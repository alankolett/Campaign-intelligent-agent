"""Print a trace with its concrete budget and counterfactual guardrails."""

import csv
import json
import sys

from tools_sql import HERE, ROOT


def review(case):
    with (
        (HERE / "evaluation/traces.jsonl").open() as log,
        (ROOT / "output.csv").open() as f,
    ):
        for raw, row in zip(log, csv.DictReader(f), strict=True):
            if row["case_id"] != case:
                continue
            trace = json.loads(raw)
            print(trace["request"]["question"], "\n", row["rationale"], "\n")
            print(
                "Delivery".ljust(28),
                "Ad".ljust(9),
                "Cap".rjust(7),
                "Spend".rjust(7),
                "Outcome".rjust(9),
                "Check".rjust(10),
                "   Reason",
            )
            for m in json.loads(row["decision_metrics_json"]):
                a = next(
                    a
                    for a in trace["decisions"]
                    if a["ad_variant_id"] == m["ad_variant_id"]
                    and a["scope"] == m["scope"]
                )
                print(
                    ",".join(m["delivery_ids"]).ljust(28),
                    m["ad_variant_id"].ljust(9),
                    str(a["cap_usd"]).rjust(7),
                    str(a["allocation_usd"]).rjust(7),
                    str(m["qualifying_outcomes"]).rjust(9),
                    str(m["secondary"]["value"]).rjust(10),
                    "%",
                    ", ".join(a["rejected_by"]) or "eligible",
                    a["reports"],
                )
            for c in json.loads(row["comparisons_json"]):
                print(json.dumps(c, ensure_ascii=False, indent=2))
            return
    raise SystemExit("No scored request " + case)


if __name__ == "__main__":
    review(sys.argv[1])
