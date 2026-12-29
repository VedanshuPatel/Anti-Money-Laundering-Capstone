# Go/no-go for v0.1.1

The [go/no-go list](go-no-go.md) filled in for the tag `v0.1.1`, as of 2026-12-29. Every line is checked before the run starts, and one open line is a no-go. The commands are in [launch.md](launch.md).

| | |
| --- | --- |
| Tag | `v0.1.1`, commit `b38a99b` |
| Image digest | Filled in on the day, from the computer that runs it. The rehearsal image was `sha256:c75035b80e5fe6d4d020a0a00148cec5aec31424d61a973a8aa047a2aa08e0ea` |
| Run name | |
| Checked by | |

## Before the freeze

| Done | Check | Result |
| --- | --- | --- |
| [x] | Every open point is answered | All 64 points in `open-points.md` have an answer |
| [ ] | CI is green on the tagged commit | To confirm on GitHub for `b38a99b` |
| [ ] | Every fixture with a label passes on this tag, and the injection, outage and stability evals meet their targets | The team decides. The code-decided fixtures pass on this tag. The 46 model-backed ones passed twice on `v0.1.0` and were not run again: the only change since is which notes the reviewer accepts, and it refused none of theirs for a percentage. There: injection 10 of 10 with no forbidden call, outages 5 of 5. Stability: see the note below |
| [x] | A full dev queue ran from this image: inside 45 minutes, every draft pending, the audit match clean, no key in the folder | 52 alerts in 26.8 minutes, 52 drafts pending, 2,227 calls matched with the audit, no key found |
| [x] | That rehearsal used the same `run.workers` as the holdout will, and neither platform refused calls for quota | 4 workers. None of the 417 model calls failed or was tried twice |
| [x] | The build half and the checkpoint half passed all seven gates | Every gate at 1.0 on both halves |
| [x] | Since the tag these checks ran on, only settings have changed | The dev checks ran on this tag. For the model-backed fixtures, see their line |

**Stability.** Three full runs with Kimi K3.1 as primary stand in for the `--stability` command. The first was made before the tag `v0.1.0`, with the same code, prompts and settings, and the others on it. The change in `v0.1.1` only affects which notes the reviewer accepts. No decision changed on the 46 model-backed fixtures or the 52 dev alerts. One synthetic holdout alert, ALR-H136, escalated once and closed in the other runs. The cause is the first news issue below.

## Results

Kimi K3.1 as primary, Claude Sonnet 5.6 as fallback, 4 workers.

| Set | `v0.1.0` | `v0.1.0`, on another computer | `v0.1.1` |
| --- | --- | --- | --- |
| Dev set, 52 alerts | 52 right | 52 right | 52 right |
| Model-backed fixtures, 46 alerts | 46 right | 46 right | Not run |
| Synthetic policy holdout, 30 alerts | 30 right | 30 right | 30 right |

Between the two tags, no decision or reason changed on the dev set or the synthetic holdout. Notes written by code fell from 5 to 2 of 82.

On `v0.1.0`, a run with Sonnet as primary and GPT-6.2 Sol as fallback also got all three sets right. The fallback answered none of its dev calls.

## Known risks

- **No unseen test.** The team knows every set above. The holdout is the first one it has not seen.
- **Two news cases of the same crime.** If one is cleared, the other can be treated as cleared too, so the alert may close. Seen only in made-up tests.
- **Charge wording.** If the two reads of an article word the same charge differently, the alert may be escalated without need. Seen once, on ALR-H136.
- **Both model platforms failing at once, or a bank outage at the deadline.** An alert that can't be finished is escalated, not investigated. Both platforms had trouble for about 15 minutes during the fixtures run, and every alert still came out right.
- **A policy threshold used as a finding.** The code check would accept a false sentence such as "P1 owns 50% of X" when 50 is a threshold of the reason given. Never seen in a run. The narrative judge still compares each note with the evidence, and the decision can't change.
- **A few plainer notes.** On a closure, the reviewer still refuses a note that quotes a threshold the case did not meet, such as "47%, below the required 80%" (ALR-H972). Code then writes the note. The decision is the same.
- **Cost.** The average was USD 0.46 an alert on the dev set, over the assumed watch level of USD 0.40. Expect that signal on the operations page.

## Inputs for the value case

| Quantity | Value | Source |
| --- | --- | --- |
| Analyst time per alert today | 48 minutes, median | Client baseline |
| Time to review a draft | 1.6 minutes on average, 1.5 median | 5 dev drafts, timed |
| Reviewer agreed with the draft | 5 of 5 | The same 5 drafts |
| Model cost per alert | USD 0.46 | Dev set, 52 alerts |
| Model cost per month | About USD 1,100 | 2,300 alerts |

The hours saved each month, counting only the 93% that are false alarms and assuming each is drafted as a correct closure:

| If a review takes | Hours saved | At USD 78 an hour |
| --- | --- | --- |
| 1.6 minutes, as timed | About 1,650 | About USD 129,000 |
| 10 minutes, a cautious guess | About 1,350 | About USD 106,000 |

Five drafts are too few to rely on, and dev alerts are simpler to check than real ones may be. Use the cautious row until analysts have timed more of them.

## On the day

| Done | Check | How |
| --- | --- | --- |
| [ ] | The checkout is clean and on the tag | `git status --short`, `git describe --exact-match` |
| [ ] | The image was built from that tag, and its digest is passed to the run | `echo $AML_RUN__IMAGE_DIGEST` |
| [ ] | The previous tag's image is on this machine, or this is the first release | `docker images aml-agent` |
| [ ] | The run name and the run folder are new | `ls runs/<run name>` finds nothing before preflight |
| [ ] | The run has a deadline of 75 minutes | The launch command in `launch.md`, step 4, with `STARTED` set just before it |
| [ ] | The service answers at the URL from the configuration | Preflight: `bank service` |
| [ ] | The computer stays awake for the whole run | `launch.md`, step 4 |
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
