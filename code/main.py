"""API and CLI. The model session is a checked first stage of each run."""

import argparse
import csv
import json
import os

from model import MODEL, SYSTEM, Router
from tools_sql import DATA, HERE, ROOT, Archive, requests


def compact(v):
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def route(batch, path):
    router = Router()
    with path.open("w", encoding="utf8") as f:
        for i, x in enumerate(batch):
            result = router.choose(x)
            assert result["tool"] in list("ABCDE"), result
            print(compact([x["case_id"], result]), file=f, flush=True)
            if i % 25 == 0:
                print("Routed", i + 1, flush=True)


def run(sample=False, stage="all"):
    batch = requests(sample)
    folder = HERE / ("sandbox" if sample else "evaluation")
    folder.mkdir(exist_ok=True)
    cache = folder / "routing.jsonl"
    if stage != "resume":
        route(batch, cache)
        if stage == "route":
            return
    from evaluation.main import evaluate
    from policy import plan

    archive = Archive()
    calls = dict(json.loads(line) for line in cache.read_text().splitlines())
    assert len(calls) == len(batch)
    output = (folder if sample else ROOT) / "output.csv"
    header = (DATA / "output.csv").read_text().strip().split(",")
    with (
        output.with_suffix(".tmp").open("w", encoding="utf8", newline="") as f,
        (folder / "traces.jsonl").open("w", encoding="utf8") as log,
    ):
        writer = csv.DictWriter(f, header, lineterminator="\n")
        writer.writeheader()
        for x in batch:
            call = calls[x["case_id"]]
            assert call["model"] == MODEL and [
                m["content"] for m in call["messages"]
            ] == [SYSTEM, x["question"]]
            trace = archive.inspect(x)
            trace["inference"] = call
            result = plan(trace)
            writer.writerow(
                {k: compact(v) if k.endswith("_json") else v for k, v in result.items()}
            )
            print(compact(trace), file=log)
    os.replace(output.with_suffix(".tmp"), output)
    evaluate(batch, folder, output, sample)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--sample", action="store_true")
    p.add_argument("--stage", choices=["route", "resume", "all"], default="all")
    run(**vars(p.parse_args()))
