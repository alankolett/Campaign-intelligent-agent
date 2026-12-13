# Cutoff · Campaign Intelligence Agent

**Would you spend the last $20?**

A $120 campaign can buy 20 projected orders across Seattle and Boston. Add a local uninstall ceiling and the best eligible plan drops to 17 orders. Cutoff books the $100 bundle and keeps $20 in reserve.

[Run locally](#run-locally) · [Inspect a decision](#inspect-a-decision) · [Audit the numbers](#audit-the-numbers)

## One constraint changes the entire buy

| Historical simulation | Seattle | Boston | Reserve | Projected orders |
|---|---:|---:|---:|---:|
| Account limit only | $60 | $60 | $0 | 20 |
| Account + market limits | $42 | $58 | $20 | 17 |

The paired bookings project four uninstalls across 40 installs, exactly 10%. Seattle alone projects 3/20, or 15%. A 12% local ceiling rules it out. The bundle projects 1/12 in Seattle and 1/18 in Boston. Its fixed price prevents spending the remaining $20 on a fraction of another booking.

## How the agent works

~~~mermaid
flowchart LR
    Q[Client request] --> M[Local Qwen router]
    Q --> S[Eight SQLite sources]
    S --> E[Evidence at cutoff]
    E --> L[Eligibility and spend limits]
    L --> A[Allocation or reserve]
    M --> P[Explanation and test design]
    A --> P
    P --> C[Plan CSV]
    C --> J[Independent evaluator]
    S --> J
~~~

| Component | Responsibility |
|---|---|
| [Archive](code/tools_sql.py) | Retrieves briefs, delivery-level snapshots and asset fingerprints using read-only SQL. |
| [Router](code/model.py) | Generates one of five analysis choices using Qwen2.5 0.5B on CPU. |
| [Ledger](code/ledger.py) | Computes unrounded ratios, ranks eligible buys and handles indivisible quotes. |
| [Creative review](code/creative.py) | Checks release-specific observations against placement requirements and served windows. |
| [Experiment planner](code/experiments.py) | Flags confounded comparisons and checks sample inventory, fees and reporting time. |
| [Evaluator](code/evaluation/main.py) | Reopens source records and checks the generated CSV, evidence and budget balance. |

## Run locally

Use Python 3.12 on Linux. From this repository root, obtain the official [HackerRank December 2026 release](https://github.com/interviewstreet/hackerrank-orchestrate-december26) and the pinned local model.

~~~bash
git clone https://github.com/interviewstreet/hackerrank-orchestrate-december26.git ../cutoff-inputs
git -C ../cutoff-inputs checkout 44cc3a7d4938176de59dc28420d9ce95839f380a
cp -R ../cutoff-inputs/dataset ./dataset
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r code/requirements.txt
curl -fL https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/qwen2.5-0.5b-instruct-q4_k_m.gguf -o model.gguf
python code/main.py --sample
python code/main.py
~~~

The first run checks the worked examples. The second generates output.csv, local traces and evaluation reports. The runtime verifies the model checksum. CPU wheels depend on platform availability.

## Inspect a decision

~~~bash
python code/review.py case_293
python code/review.py case_442
python code/test_audit.py
~~~

After a full run, use `python code/main.py --stage resume` to replay saved routing choices and recompute the plans. Each request has its own independent budget.

## Audit the numbers

| Original local run | Result |
|---|---:|
| Worked allocations matched by scope, ad and amount | 37/37 |
| Generated plans passing automated checks | 500/500 |
| Deliberate corruptions caught by the test suite | 12/12 |
| Model calls | 500 |
| Input + output tokens | 74,311 + 500 |
| Provider API fees | $0 |

These measurements describe local verification. Electricity and compute time were unpriced. The evaluator checks arithmetic and evidence consistency. Causal attribution and visual interpretation still need review.

## Where the approach can fail

Divisible bookings assume constant marginal returns. Diminishing returns would require a response curve per placement. The parser and annotated frame observations target this release. New campaigns need renewed creative review. The router favored funnel analysis in 368 of 500 cases, so required checks run for every route.

Built for HackerRank Orchestrate with OpenAI Codex assistance on implementation, media review and testing. Campaign inference uses local Qwen weights. The public source package excludes participant conversations, generated submissions and supplied datasets.
