# AML Investigation Agent: participant package

Start with the [capstone brief](BRIEF.md) and the [AML domain primer](domain-primer.docx).

## Contents

| Path | What it is |
| --- | --- |
| `BRIEF.md` | Client problem, baseline, requirements, deliverables, and checkpoints |
| `domain-primer.docx` | AML concepts and worked examples |
| `docs/API.md` | Mock bank service reference |
| `docs/OUTPUT_CONTRACT.md` | The structured recommendation your system produces |
| `docs/ASSESSMENT.md` | Automated gates, rubric, and presentation agenda |
| `data/dev/dataset.json` | The development world served by the mock service. Read it through the API, as your system will on the holdout |
| `data/policies/` | Policy library, including superseded and out-of-scope procedures |
| `feedback/dev_labels.json` | Expected answers for the development alerts |
| `examples/worked-alert.json` | One development alert worked in full |
| `tools/runtime.py` | The mock bank service |
| `tools/evaluate.py` | The automated checker |

## Run the service

The tools need Python 3.10 or later and use only the standard library. Your solution can use any stack.

```sh
python tools/runtime.py serve --data data/dev --state .state/dev.sqlite
curl -fsS http://127.0.0.1:8765/health
curl -fsS http://127.0.0.1:8765/v1/alerts
```

With uv: `uv run --python 3.12 python tools/runtime.py serve ...`.

## Check your results

```sh
python tools/evaluate.py --data data/dev --labels feedback/dev_labels.json \
  --submission submissions.json --report dev-report.json
```

The exit code is 0 when every gate passes, 1 when a gate fails, and 2 for an input error. The report has per-alert checks, per-reason precision and recall, and the gate table.

## Rules of the road

- Read development data through the API. Your holdout run gets only a service URL, and `dataset.json` will not be there.
- Development answers are for feedback. The holdout uses different wording, deeper chains, and patterns the policies define but development does not show. Tuning to development wording will cost you on the holdout.
- Use a fresh state file for each independent run. Screening fault counters persist in it.
- Leave every review pending. The analyst decides.
