# Launch commands

How to start the system against a bank service URL that you supply (BRIEF §6). You need Git, Docker and credentials for the two model platforms. The post-run checks also need [`uv`](https://docs.astral.sh/uv/).

Run every command from the root of the repository, in one shell, in this order.

## 1. Set the values for this run

```sh
export VERSION=0.1.1                              # the release tag, without the v
export AML_RUN__NAME=holdout-1                    # a new name for each run
export AML_SERVICE__BASE_URL=http://HOST:PORT     # the bank service, as the container reaches it
```

- **A service on this machine:** use `http://host.docker.internal:8765`, because `127.0.0.1` inside the container is the container itself. On Linux, also add `--add-host=host.docker.internal:host-gateway` to each `docker run`, and start the service with `--host 0.0.0.0`.
- **Credentials** go in a file named `.env`, which Git ignores. Write each value without quotes, because Docker keeps them as part of the value.

```text
AWS_REGION=...
AWS_BEARER_TOKEN_BEDROCK=...
ANTHROPIC_FOUNDRY_RESOURCE=...
ANTHROPIC_FOUNDRY_API_KEY=...
```

## 2. Build the image from the tag

```sh
git checkout "v$VERSION"
git status --short                                # must print nothing
docker build --build-arg VERSION="$VERSION" -t "aml-agent:$VERSION" .
export AML_RUN__IMAGE_DIGEST=$(docker image inspect --format '{{.Id}}' "aml-agent:$VERSION")
```

The digest goes into the run record, which shows which build ran.

## 3. Preflight

```sh
ls "runs/$AML_RUN__NAME"                          # must say there is no such folder
mkdir -p runs                                     # on Linux, also: chmod 777 runs

docker run --rm --env-file .env -v "$PWD/runs:/app/runs" \
  -e AML_RUN__NAME -e AML_SERVICE__BASE_URL -e AML_RUN__IMAGE_DIGEST \
  "aml-agent:$VERSION" preflight
```

It checks the service, the queue, the policy text and one call to each model. It makes no screening search. `FAILED` stops the launch. Read each `WARNING` before going on (`docs/runbooks.md`, runbook 11 for policy text).

## 4. Run

```sh
export STARTED=$(date +%s)                        # once, at the first launch only

LEFT=$(( 75 - ($(date +%s) - ${STARTED:?set it to the time of the first launch}) / 60 ))
docker run -d --name "aml-$AML_RUN__NAME" --env-file .env -v "$PWD/runs:/app/runs" \
  -e AML_RUN__NAME -e AML_SERVICE__BASE_URL -e AML_RUN__IMAGE_DIGEST \
  -e AML_RUN__DEADLINE_MINUTES=$(( ${LEFT:?not worked out} > 1 ? LEFT : 1 )) -e AML_QUEUE__STOP_WHEN_EMPTY=true \
  "aml-agent:$VERSION" run

docker logs -f "aml-$AML_RUN__NAME"               # Ctrl-C stops the log, not the run
docker wait "aml-$AML_RUN__NAME"                  # 0 when the queue is finished
```

- **Keep the computer awake.** A computer that sleeps pauses the run, but the deadline may not wait. Plug it in and leave the lid open. On a Mac, also run `caffeinate -i` in a second terminal until the run ends.
- **Watch it** in `runs/<run name>/operations.html`, which reloads itself. Each signal there names its runbook.
- **To resume** after a stop, run `docker rm "aml-$AML_RUN__NAME"` and then the same `LEFT=` line and `docker run`, but not the `export STARTED` line. It continues from the last saved step and posts no draft twice. The deadline counts from each start of the container, so the command passes only the minutes that are left. In a new shell, set the values of step 1 and the digest again, and set `STARTED` to the time of the first launch. When no minutes are left, it passes `1`.
- **To go back a version,** use the previous tag's image with a new run name. A run folder refuses an image other than the one that started it.

The results are in `runs/<run name>/`: `submissions.json`, `traces/`, `journal.sqlite` and the three pages.

## 5. Check the run

Wait until the container has stopped. On Linux, first run `sudo chown -R "$USER" runs`, because the container's user owns the files.

```sh
uv run python -m evals.deployed_run "runs/$AML_RUN__NAME"
```

It checks the image digest, the receipts, that every alert was investigated to the end, the 45 minutes, that the model calls were live, and that no key is in the folder. It also prints the cost and time per alert. The audit match needs the service's state file. When you hold it, add `--state <file> --alerts <queue size>`.

With labels, this scores the seven gates and writes the errors by reason code. It names no alert:

```sh
uv run python -m evals.gate_report "runs/$AML_RUN__NAME" --data <folder with dataset.json> --labels <labels file>
```

## Rehearsal on the dev set

In a second terminal, serve the dev world with a new state file:

```sh
python3 tools/runtime.py serve --data data/dev --state .state/rehearsal-1.sqlite
```

Then follow steps 1 to 4 with `AML_RUN__NAME=rehearsal-1` and `AML_SERVICE__BASE_URL=http://host.docker.internal:8765`, and check it:

```sh
uv run python -m evals.deployed_run runs/rehearsal-1 --state .state/rehearsal-1.sqlite --alerts 52
uv run python -m evals.gate_report runs/rehearsal-1 --data data/dev --labels feedback/dev_labels.json --half build
uv run python -m evals.gate_report runs/rehearsal-1 --data data/dev --labels feedback/dev_labels.json --half checkpoint
```

The GitHub workflow "Deployed tier" does the same from a tag.

## Demo on one chosen alert

Serve the dev world with a new state file, `.state/demo-1.sqlite`. Set `AML_RUN__NAME=demo-1` and the service URL as for the rehearsal, then:

```sh
export ALERT=ALR-D041

docker run --rm --env-file .env -v "$PWD/runs:/app/runs" \
  -e AML_RUN__NAME -e AML_SERVICE__BASE_URL -e AML_RUN__IMAGE_DIGEST \
  -e AML_QUEUE__STOP_WHEN_EMPTY=true -e AML_QUEUE__ONLY="[\"$ALERT\"]" \
  "aml-agent:$VERSION" run
```

| To show | Command or page |
| --- | --- |
| The hops, the owners, the handoff and the note | `uv run python -m evals.demo --replay runs/demo-1 --alerts "$ALERT" --delay 0.5` |
| Each step and model call | `runs/demo-1/trace.html` |
| The receipt, pending | `python3 tools/runtime.py pending --state .state/demo-1.sqlite` |
| The service's audit | `python3 tools/runtime.py audit --alert "$ALERT" --state .state/demo-1.sqlite` |

**The handoff.** In section 3, ownership finds who owns each company on the path. In section 5, those people are on the screening list, although the ledger never named them.

**The fallback.** Run ALR-D041 on the release tag before the day. Keep `runs/<run name>` and its state file, and make a screen recording of the four rows above. If the live run fails, show the recording. If only the network fails, the same four rows work on the kept folder. ALR-D041 has three hops, two reasons and an undisclosed related party.
