"""Mutation suite. Only in-memory copies are changed."""

import copy
import csv
import json
import unittest

from evaluation.main import Judge, unpack
from tools_sql import HERE, ROOT, requests


class Tamper(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.judge = Judge()
        with (
            (ROOT / "output.csv").open() as f,
            (HERE / "evaluation/traces.jsonl").open() as log,
        ):
            cls.cases = list(
                zip(
                    requests(False),
                    map(json.loads, log),
                    map(unpack, csv.DictReader(f)),
                    strict=True,
                )
            )

    def run_fault(
        self, change, expected, pred=lambda x, t, y: bool(y["allocations_json"])
    ):
        x, t, y = copy.deepcopy(next(e for e in self.cases if pred(*e)))
        self.assertEqual(self.judge.audit(x, t, y), [])
        change(t, y)
        self.assertIn(expected, " ".join(self.judge.audit(x, t, y)))

    def test_future(self):
        self.run_fault(
            lambda t, y: t["deliveries"][0]["outcome_reports"][0].update(
                reported_on="2099-01-01"
            ),
            "future record",
        )

    def test_overspend(self):
        self.run_fault(
            lambda t, y: y["allocations_json"][0].update(allocation_usd=5000),
            "reconcile spend",
        )

    def test_omitted_citations(self):
        self.run_fault(lambda t, y: y.update(evidence_refs_json=[]), "cite scope")

    def test_wrong_rate(self):
        self.run_fault(
            lambda t, y: y["decision_metrics_json"][0]["secondary"].update(value=101),
            "recompute audit",
        )

    def test_wrong_metric(self):
        self.run_fault(
            lambda t, y: y["decision_metrics_json"][0]["primary"].update(value=1000000),
            "recompute",
        )

    def test_arm(self):
        self.run_fault(
            lambda t, y: y["comparisons_json"][0].update(arms=["wrong"]),
            "missing arm",
            lambda x, t, y: any(
                b["status"] == "analyzed" for b in y["comparisons_json"]
            ),
        )

    def test_fake_quote(self):
        self.run_fault(
            lambda t, y: y["comparisons_json"][-1].update(estimated_cost_usd=0),
            "reprice",
            lambda x, t, y: "separate test slot" in x["question"],
        )

    def test_window(self):
        self.run_fault(
            lambda t, y: y["comparisons_json"][-1].update(result_date="2020-01-01"),
            "sample throughput",
            lambda x, t, y: "January 31" in x["question"],
        )

    def test_creative(self):
        self.run_fault(
            lambda t, y: y["creative_recommendations_json"][0].update(
                reference="invented cue"
            ),
            "creative reference",
        )

    def test_null(self):
        def wrong(t, y):
            next(
                z
                for z in y["decision_metrics_json"]
                if z["primary"]["status"] == "pending"
            )["qualifying_outcomes"] = 0

        self.run_fault(
            wrong,
            "qualified counts",
            lambda x, t, y: any(
                z["primary"]["status"] == "pending" for z in y["decision_metrics_json"]
            ),
        )

    def test_bound(self):
        def wrong(t, y):
            next(
                z
                for z in y["decision_metrics_json"]
                if z["secondary"]["status"] == "partial_window"
            )["secondary"]["worst_case_pct"] = 9

        self.run_fault(
            wrong, "bound unresolved", lambda x, t, y: "worst-case" in x["question"]
        )

    def test_projected(self):
        self.run_fault(
            lambda t, y: next(z for z in y["decision_metrics_json"] if "forecast" in z)[
                "forecast"
            ].update(whole_outcomes=777),
            "floor the forecast",
            lambda x, t, y: "No partial blocks" in x["question"],
        )


if __name__ == "__main__":
    unittest.main()
