# Go/no-go for the holdout session

Fill in one copy for each release tag. Every line is checked before the run starts, and one open line is a no-go. The commands are in [launch.md](launch.md).

| | |
| --- | --- |
| Tag | |
| Image digest | |
| Run name | |
| Checked by | |

## Before the freeze

| Done | Check | How |
| --- | --- | --- |
| [ ] | Every open point is answered | `docs/open-points.md`: no empty answer |
| [ ] | CI is green on the tagged commit | GitHub, "All checks" |
| [ ] | Every fixture with a label passes on this tag, and the injection, outage and stability evals meet their targets | `python -m evals.fixtures --stability`, then `python -m evals.report --live --judge evals/quote_support_sample` |
| [ ] | A full dev queue ran from this image: inside 45 minutes, every draft pending, the audit match clean, no key in the folder | `python -m evals.deployed_run ... --state ... --alerts 52` |
| [ ] | That rehearsal used the same `run.workers` as the holdout will, and neither platform refused calls for quota | `operations.html` of the rehearsal |
| [ ] | The build half and the checkpoint half passed all seven gates | `python -m evals.gate_report ... --half build`, then `--half checkpoint` |
| [ ] | The blind set passed all seven gates on this tag. Its writer runs it and shares only the gate report | `python -m evals.gate_report` |
| [ ] | The production-readiness review is done and its blockers are closed | The review |
| [ ] | The demo's fallback is recorded on this tag | The recording opens on the presentation machine |
| [ ] | Since the second blind run, only settings have changed | `git diff --stat <tag of the blind run> <this tag>` names only `config/run.toml`, `config/rulings.toml`, `config/settings_table.toml` and documents |

## On the day

| Done | Check | How |
| --- | --- | --- |
| [ ] | The checkout is clean and on the tag | `git status --short`, `git describe --exact-match` |
| [ ] | The image was built from that tag, and its digest is passed to the run | `echo $AML_RUN__IMAGE_DIGEST` |
| [ ] | The previous tag's image is on this machine, or this is the first release | `docker images aml-agent` |
| [ ] | The run name and the run folder are new | `ls runs/<run name>` finds nothing before preflight |
| [ ] | The run has a deadline of 75 minutes | The launch command in `launch.md`, step 4, with `STARTED` set just before it |
| [ ] | The service answers at the URL from the configuration | Preflight: `bank service` |
| [ ] | The queue is not empty | Preflight: `alert queue` |
| [ ] | The policy text matches the reviewed text, or the team has seen the warning | Preflight: one line per policy |
| [ ] | One call works on each model platform | Preflight: `bedrock` and `foundry` are both `OK` |
| [ ] | No screening search has been made | The run folder holds only `traces/none.jsonl`, and no line in it is a screening search |
| [ ] | The assessors' state file is fresh | Ask them |
| [ ] | The credentials are in the environment and in no file that is shared | `python -m repo_checks.secret_scan runs/<run name>` |

## In the first two minutes

| Done | Check | How |
| --- | --- | --- |
| [ ] | Traces are being written | `runs/<run name>/traces/` has a file named after an alert |
| [ ] | Every breaker is closed | `operations.html` |

## After the run

| Done | Check | How |
| --- | --- | --- |
| [ ] | The digest is in the run record, every draft has a pending receipt, and no key is in the folder | `python -m evals.deployed_run runs/<run name>` |
| [ ] | Nothing is waiting under "Needs an operator" | `operations.html` |
