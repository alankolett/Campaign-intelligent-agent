"""Read only evidence. Every delivery keeps its own report history and asset fingerprint."""

import csv
import hashlib
import json
import re
import sqlite3
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent if (HERE.parent / "dataset").exists() else HERE
DATA = ROOT / "dataset"


def requests(sample):
    with (DATA / (("sample_" if sample else "") + "marketing_requests.csv")).open(
        encoding="utf8"
    ) as f:
        return list(csv.DictReader(f))


ASSETS = json.loads((HERE / "assets.json").read_text())


@lru_cache(None)
def digest(media):
    value = hashlib.sha256((DATA / media).read_bytes()).hexdigest()
    if value != ASSETS[media]:
        raise ValueError("Review changed asset before use: " + media)
    return value


class Archive:
    def __init__(self):
        self.c = sqlite3.connect(":memory:", uri=True)
        self.c.row_factory = sqlite3.Row
        for i, p in enumerate(sorted(DATA.glob("*.sqlite"))):
            self.c.execute(f"attach ? as d{i}", (p.as_uri() + "?mode=ro",))
        self.c.execute("pragma query_only=on")
        self.briefs = {}
        for p in (DATA / "campaign_briefs").glob("*.md"):
            body = p.read_text()
            self.briefs[re.search("campaign_[0-9]+", body)[0]] = dict(
                path=p.name, body=body
            )

    def query(self, q, *args):
        return [dict(r) for r in self.c.execute(q, args)]

    def inspect(self, x):
        cutoff = x["as_of"]
        rows = self.query(
            """select * from case_scopes join delivery_report using(scope_id)
            join ads using(ad_id) where (case_id=? or
            (case_id is null and ad_source='peer' and campaign_id=? and
            (delivery_id=? or ?=1))) and delivery_date<=? order by delivery_id""",
            x["case_id"],
            x["campaign_id"],
            next(iter(re.findall(r"delivery_\d+", x["question"])), ""),
            int(
                "Ford Pro" in x["question"]
                or "Meesho" in x["question"]
                and "reference extract" not in x["question"]
            ),
            cutoff,
        )
        for d in rows:
            d["assets"] = {
                m: digest(m) for m in (d["media_path"] or "").splitlines() if m
            }
            for t in (
                "outcome_reports",
                "secondary_reports",
                "video_segment_metrics",
                "ab_tests",
            ):
                d[t] = self.query(
                    f"select * from {t} where delivery_id=? and reported_on<=? order by reported_on desc,rowid desc",
                    d["delivery_id"],
                    cutoff,
                )
            d["limits"] = self.query(
                """select * from ad_limits where scope_id=? and ad_id=?
                and reported_on<=? and effective_on<=? order by effective_on desc,reported_on desc,rowid desc""",
                d["scope_id"],
                d["ad_id"],
                cutoff,
                cutoff,
            )
        return dict(request=x, brief=self.briefs[x["campaign_id"]], deliveries=rows)
