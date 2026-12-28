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

---

# Northmarsh AML Investigation Agent (Implementation Guide)

The sections above are the original capstone participant package instructions. Everything below covers building and running the agent, tests, evaluation suites, and project documentation.

## Overview

`aml-agent` investigates Northmarsh AML alerts end to end and queues structured, analyst-ready draft reviews (never approving or closing alerts autonomously):

- **Deterministic investigation & case graph:** Traces fund flows, resolves multi-hop effective beneficial ownership, checks related parties, and runs sanctions screening via a per-alert NetworkX case graph (`src/aml_agent/graph/`).
- **Edition-aware policy engine:** Selects the active alert and screening policies from the review date (`POL-ALERT-2025`, `POL-ALERT-2026`, `POL-SCREEN-2024`, `POL-SCREEN-2026`) and computes disposition and reason codes in deterministic code (`src/aml_agent/policy/`).
- **Scoped model agents with guardrails:** Document extraction, adverse media extraction, funnel activity comparison, policy gap review, case note writing, and citation/narrative verification run with PII masking (`MaskingModelClient`), independent second reads before closure, and strict schema validation.
- **Multi-provider failover & resilience:** Configured in [config/run.toml](config/run.toml) with Microsoft Foundry (`claude-sonnet-5-6`, `effort = "medium"`) as primary and Amazon Bedrock (`us.openai.gpt-6.2-sol`) as fallback, backed by per-dependency circuit breakers, bounded retries, SQLite step checkpointing (`journal.sqlite`), and JSONL audit traces (`traces/*.jsonl`).

## Configuration and Credentials

Runtime defaults live in [config/run.toml](config/run.toml). Any setting can be overridden with `AML_<SECTION>__<KEY>` environment variables (for example `AML_RUN__NAME`, `AML_SERVICE__BASE_URL`, `AML_RUN__WORKERS`, `AML_RUN__DEADLINE_MINUTES`, `AML_QUEUE__STOP_WHEN_EMPTY`, `AML_QUEUE__ONLY`, `AML_LLM__PRIMARY__PLATFORM`, `AML_LLM__PRIMARY__MODEL`, `AML_LLM__PRIMARY__EFFORT`).

Store provider secrets in a local, untracked `.env` file (never commit secrets) and pass `--env-file .env`:

| Platform | Required environment variables |
| --- | --- |
| Microsoft Foundry (primary) | `ANTHROPIC_FOUNDRY_RESOURCE`, `ANTHROPIC_FOUNDRY_API_KEY` |
| Amazon Bedrock (fallback) | `AWS_REGION` and `AWS_BEARER_TOKEN_BEDROCK` (or standard AWS credentials) |

## Running the Agent

The agent is packaged and run with Docker (ADR 0007). The image bundles only `src/` and `config/` and writes persistent run artifacts (`submissions.json`, `journal.sqlite`, `traces/*.jsonl`, `operations.html`, `trace.html`, `submissions.html`) to the mounted `/app/runs` volume.

```sh
# 1. Build the container image
docker build --build-arg VERSION=0.1.0 -t aml-agent:0.1.0 .

# 2. Run preflight (checks bank service, alert queue, policies, and both model platforms)
docker run --rm --env-file .env \
  -v "$(pwd)/runs:/app/runs" \
  -e AML_RUN__NAME=holdout-1 \
  -e AML_SERVICE__BASE_URL=http://host.docker.internal:8765 \
  aml-agent:0.1.0 preflight

# 3. Run the investigation queue worker
docker run --rm --env-file .env \
  -v "$(pwd)/runs:/app/runs" \
  -e AML_RUN__NAME=holdout-1 \
  -e AML_SERVICE__BASE_URL=http://host.docker.internal:8765 \
  -e AML_QUEUE__STOP_WHEN_EMPTY=true \
  -e AML_RUN__DEADLINE_MINUTES=75 \
  aml-agent:0.1.0 run

# 4. Regenerate trace.html and submissions.html for a stopped run (optional)
docker run --rm \
  -v "$(pwd)/runs:/app/runs" \
  aml-agent:0.1.0 pages /app/runs/holdout-1
```

Re-running with the same `AML_RUN__NAME` resumes cleanly from `journal.sqlite` without duplicate review posts. On Linux, pass `--add-host=host.docker.internal:host-gateway` (or the target service URL directly) if the bank service runs on the host.

### Commands and exit codes

The container entrypoint is `python -m aml_agent` (also installed as `aml-agent`):

| Command | Purpose | Exit codes |
| --- | --- | --- |
| `preflight [--config PATH]` | Verify service, queue, policy library, and model platforms | `0` ready, `1` blocked, `2` invalid config |
| `run [--config PATH]` | Poll queue, investigate alerts, post pending reviews, write outputs | `0` complete, `1` failed/stopped, `2` invalid config |
| `pages <run_folder>` | Regenerate `trace.html` and `submissions.html` from a stopped run | `0` written, `2` invalid folder |

## Tests and Quality Checks

All CI checks run offline with no cloud credentials (Python 3.12+):

```sh
pytest -m "not live and not slow"                                             # fast unit & contract suite
pytest -m "not live"                                                          # full CI suite (includes local HTTP & SQLite)
pytest -m "not live and not slow" --cov=src/aml_agent --cov-report=term-missing:skip-covered
ruff check src tests evals repo_checks
ruff format --check src tests evals repo_checks
mypy src
python -m repo_checks.import_rule
python -m repo_checks.dataset_rule
python -m repo_checks.dev_wording
python -m repo_checks.secret_scan
python -m repo_checks.image_contents aml-agent:0.1.0
```

## Evaluation Suites (`evals/`)

| Suite | Command | Notes |
| --- | --- | --- |
| BP-14 fixtures (offline) | `python -m evals.fixtures` | 61 deterministic code-decided alerts |
| BP-14 fixtures (live) | `python -m evals.fixtures --live` | 43 model-backed alerts (documents, media, funnel, prompt injection) |
| BP-14 stability | `python -m evals.fixtures --stability` | Runs model fixtures 3 times to check disposition consistency |
| Dev Build half (28 alerts) | `python -m evals.build_half --live` | Full pipeline + kit scorer on the frozen 28-alert build split |
| Synthetic Policy Holdout (offline) | `python -m evals.policy_holdout.check` | Verifies 162 independent review hashes and 30-alert queue |
| Synthetic Policy Holdout (live) | `python -m evals.policy_holdout.check --live --workers 4` | Supports `--platform`, `--model`, `--effort` ([details](evals/policy_holdout/README.md)) |
| Eval summary report | `python -m evals.report` | Aggregates metrics across saved runs (`--live` to include live evals) |
| Service audit cross-check | `python -m evals.audit_match runs/<run_name> --state <state.sqlite>` | Matches every bank service call with our trace |

## Documentation

| Document | Contents |
| --- | --- |
| [docs/architecture.md](docs/architecture.md) | Package layout, pipeline stages, and data flow |
| [docs/contracts.md](docs/contracts.md) | Typed contracts, ports, error taxonomy, and schema versioning |
| [docs/runbooks.md](docs/runbooks.md) | Operator runbooks for preflight, outages, resume, and incident handling |
| [docs/reliability-slo.md](docs/reliability-slo.md) | Retry policies, circuit breakers, failover rules, and SLO targets |
| [docs/security-guardrails.md](docs/security-guardrails.md) | Prompt-injection defenses, PII masking, and read-only enforcement |
| [docs/test-strategy.md](docs/test-strategy.md) | Test pyramid, contract suites, and evaluation gates |
| [docs/open-points.md](docs/open-points.md) | Policy interpretation rulings (`OP-nn`) linked to fixtures |
| [docs/adr/](docs/adr/) | Architecture decision records (`0001`–`0008`) |
| [evals/policy_holdout/README.md](evals/policy_holdout/README.md) | 30-alert independently reviewed synthetic policy holdout guide |
| [GLOSSARY.md](GLOSSARY.md) | Domain and system terminology |
| [CHANGELOG.md](CHANGELOG.md) | Release and build history |
