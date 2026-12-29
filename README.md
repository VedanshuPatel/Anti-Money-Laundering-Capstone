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

The sections above are the original capstone participant package instructions. Everything below covers the implemented agent, Docker runtime, local tests, evaluation suites, and project documentation.

## Overview

`aml-agent` investigates Northmarsh AML alerts end to end and queues structured, analyst-ready draft reviews (never approving or closing alerts autonomously):

- **Deterministic investigation & case graph:** Traces fund flows, resolves multi-hop effective beneficial ownership, checks related parties, and runs sanctions screening via a per-alert NetworkX case graph (`src/aml_agent/graph/`).
- **Edition-aware policy engine:** Selects active alert and screening policies from the review date (`POL-ALERT-2025`, `POL-ALERT-2026`, `POL-SCREEN-2024`, `POL-SCREEN-2026`) and computes disposition and reason codes in deterministic code (`src/aml_agent/policy/`).
- **Scoped model agents with guardrails:** Document extraction, adverse media extraction, funnel activity comparison, policy gap review, case note writing, and citation/narrative verification run with PII masking (`MaskingModelClient`), independent second reads before closure, and strict schema validation.
- **Multi-provider failover & resilience:** Configured in [config/run.toml](config/run.toml) with Amazon Bedrock (`global.moonshotai.kimi-k3.1`, `effort = "max"`) as primary and Microsoft Foundry (`claude-sonnet-5-6`, `effort = "medium"`) as fallback, backed by per-dependency circuit breakers, bounded retries, SQLite step checkpointing (`journal.sqlite`), and JSONL audit traces (`traces/*.jsonl`).

## Prerequisites

- **Running the agent:** Docker Engine (container image holds `src/` and `config/` only, per [ADR 0007](docs/adr/0007-container-as-deployed-unit.md)).
- **Local tests & evaluations:** Python **3.12+** and [`uv`](https://docs.astral.sh/uv/) (`uv sync`).

## Project Structure

```text
.
├── src/aml_agent/          # Agent package (adapters, agents, graph, pipeline, policy, prompts, resilience, runtime)
├── config/                 # Runtime config (run.toml), policy settings/rulings tables, versioned prompts
├── evals/                  # Evaluation harnesses (fixtures, build_half, policy_holdout, demo, report, audit_match)
├── tests/                  # Unit, contract, eval, and live test suites
├── repo_checks/            # Repository guardrails (import_rule, dataset_rule, dev_wording, secret_scan, image_contents)
├── docs/                   # Architecture, contracts, runbooks, SLOs, security guardrails, ADRs
├── Dockerfile              # Production container image (src/ and config/ only)
└── pyproject.toml          # Project metadata, dependencies, pytest/ruff/mypy settings
```

## Configuration and Credentials

Runtime defaults live in [config/run.toml](config/run.toml). Any setting can be overridden with `AML_<SECTION>__<KEY>` environment variables (for example `AML_RUN__NAME`, `AML_SERVICE__BASE_URL`, `AML_RUN__WORKERS`, `AML_RUN__DEADLINE_MINUTES`, `AML_QUEUE__STOP_WHEN_EMPTY`, `AML_QUEUE__ONLY`, `AML_LLM__PRIMARY__PLATFORM`, `AML_LLM__PRIMARY__MODEL`, `AML_LLM__PRIMARY__EFFORT`).

Store provider secrets in a local, untracked `.env` file (never commit secrets) and pass `--env-file .env`:

| Platform | Required environment variables |
| --- | --- |
| Amazon Bedrock (primary) | `AWS_REGION` and `AWS_BEARER_TOKEN_BEDROCK` (or standard AWS credentials) |
| Microsoft Foundry (fallback) | `ANTHROPIC_FOUNDRY_RESOURCE`, `ANTHROPIC_FOUNDRY_API_KEY` |

## Running the Agent

The exact launch commands for a release, the rehearsal and the demo are in [docs/launch.md](docs/launch.md). In short:

Build and run the agent with Docker. Persistent run outputs (`submissions.json`, `journal.sqlite`, `traces/*.jsonl`, `operations.html`, `trace.html`, `submissions.html`) are written to the mounted `/app/runs` volume.

```sh
# 1. Build the container image
docker build --build-arg VERSION=0.1.1 -t aml-agent:0.1.1 .

# 2. Preflight (checks bank service, alert queue, policies, and both model platforms)
docker run --rm --env-file .env \
  -v "$(pwd)/runs:/app/runs" \
  -e AML_RUN__NAME=holdout-1 \
  -e AML_SERVICE__BASE_URL=http://host.docker.internal:8765 \
  aml-agent:0.1.1 preflight

# 3. Run the investigation queue worker
docker run --rm --env-file .env \
  -v "$(pwd)/runs:/app/runs" \
  -e AML_RUN__NAME=holdout-1 \
  -e AML_SERVICE__BASE_URL=http://host.docker.internal:8765 \
  -e AML_QUEUE__STOP_WHEN_EMPTY=true \
  -e AML_RUN__DEADLINE_MINUTES=75 \
  aml-agent:0.1.1 run

# 4. Regenerate trace.html and submissions.html for a stopped run (optional)
docker run --rm \
  -v "$(pwd)/runs:/app/runs" \
  aml-agent:0.1.1 pages /app/runs/holdout-1
```

Re-running with the same `AML_RUN__NAME` resumes from `journal.sqlite` without duplicate review posts. On Linux, pass `--add-host=host.docker.internal:host-gateway` (or the service URL directly) when connecting to a host bank service.

### Commands and exit codes

Container entrypoint: `python -m aml_agent` (also installed as `aml-agent`).

| Command | Purpose | Exit codes |
| --- | --- | --- |
| `preflight [--config PATH]` | Verify service, queue, policy library, and model platforms | `0` ready, `1` blocked, `2` invalid config |
| `run [--config PATH]` | Poll queue, investigate alerts, post pending reviews, write outputs | `0` complete, `1` failed/stopped, `2` invalid config |
| `pages <run_folder>` | Regenerate `trace.html` and `submissions.html` from a stopped run | `0` written, `2` invalid folder |

## Tests and Quality Checks

All CI checks run offline with no cloud credentials (after `uv sync`):

```sh
uv run pytest -m "not live and not slow"                                             # fast unit & contract suite
uv run pytest -m "not live"                                                          # full CI suite (includes local HTTP & SQLite)
uv run pytest -m "not live and not slow" --cov=src/aml_agent --cov-report=term-missing:skip-covered

uv run ruff check src tests evals repo_checks
uv run ruff format --check src tests evals repo_checks
uv run mypy src

uv run python -m repo_checks.import_rule
uv run python -m repo_checks.dataset_rule
uv run python -m repo_checks.dev_wording
uv run python -m repo_checks.secret_scan
uv run python -m repo_checks.image_contents aml-agent:0.1.1
```

## Evaluation Suites

Run locally from the repository checkout (each harness starts a disposable local bank service automatically):

```sh
# Offline (free, no cloud credentials)
uv run --no-env-file python -m evals.fixtures                    # 61 code-decided BP-14 fixtures
uv run --no-env-file python -m evals.policy_holdout.check        # verify 162 review hashes & 30-alert holdout queue
uv run --no-env-file python -m evals.demo --fixture S-07b        # step-by-step terminal walkthrough (no LLM)

# Live (requires provider credentials in .env)
uv run --env-file .env python -m evals.fixtures --live           # 46 model-backed BP-14 fixtures (--stability for 3x run)
uv run --env-file .env python -m evals.build_half --live         # 28-alert Dev Build half + kit scorer
uv run --env-file .env python -m evals.policy_holdout.check --live --workers 4
uv run --env-file .env python -m evals.demo --live --alerts ALR-D001 ALR-D043

# Reports & audit cross-check
uv run --no-env-file python -m evals.report
uv run --no-env-file python -m evals.audit_match runs/<run_name> --state <state.sqlite>
```

See [evals/policy_holdout/README.md](evals/policy_holdout/README.md) for `--platform` / `--model` / `--effort` overrides and holdout details, and [docs/test-strategy.md](docs/test-strategy.md) for evaluation gates.

## Documentation

| Document | Contents |
| --- | --- |
| [docs/architecture.md](docs/architecture.md) | Package layout, pipeline stages, and data flow |
| [docs/contracts.md](docs/contracts.md) | Typed contracts, ports, error taxonomy, and schema versioning |
| [docs/launch.md](docs/launch.md) | Exact launch commands: release, rehearsal, demo and post-run checks |
| [docs/go-no-go.md](docs/go-no-go.md) | Checklist for the holdout session |
| [docs/runbooks.md](docs/runbooks.md) | Operator runbooks for preflight, outages, resume, and incident handling |
| [docs/reliability-slo.md](docs/reliability-slo.md) | Retry policies, circuit breakers, failover rules, and SLO targets |
| [docs/security-guardrails.md](docs/security-guardrails.md) | Prompt-injection defenses, PII masking, and read-only enforcement |
| [docs/test-strategy.md](docs/test-strategy.md) | Test pyramid, contract suites, and evaluation gates |
| [docs/open-points.md](docs/open-points.md) | Policy interpretation rulings (`OP-nn`) linked to fixtures |
| [docs/adr/](docs/adr/) | Architecture decision records (`0001`–`0008`) |
| [evals/policy_holdout/README.md](evals/policy_holdout/README.md) | 30-alert independently reviewed synthetic policy holdout guide |
| [GLOSSARY.md](GLOSSARY.md) | Domain and system terminology |
| [CHANGELOG.md](CHANGELOG.md) | Release and build history |
