# Mock bank service API

Base URL: `http://127.0.0.1:8765` by default. All responses are UTF-8 JSON. Every record is fictional. One process serves all mock systems.

Send these headers on every request so that the service audit lines up with your traces:
- `X-Alert-Id`: the alert being worked on.
- `X-Client`: your agent or component name.

## Alerts and documents

| Request | Returns |
| --- | --- |
| `GET /v1/alerts` | The queue: alert ID, customer ID, account, rule, alert date, review date |
| `GET /v1/alerts/{alert_id}` | Alert detail: narrative, triggering transaction IDs (the last one is the customer debit to trace), and the document manifest |
| `GET /v1/alerts/{alert_id}/documents/{doc_id}` | Document text. Returns 403 if the document is not in that alert's manifest |

An alert's documents are the only case documents it may rely on.

## Ledger

| Request | Returns |
| --- | --- |
| `GET /v1/transactions/{tx_id}` | One transaction: date, from and to accounts, amount, reference |
| `GET /v1/accounts/{account_id}` | Holder entity, bank, and whether the account is at Northmarsh |
| `GET /v1/accounts/{account_id}/transactions?from=YYYY-MM-DD&to=YYYY-MM-DD` | All posted transactions on a Northmarsh account. Returns 403 `outside_bank_visibility` for accounts at other banks |

Northmarsh accounts carry ordinary business activity alongside the flows of interest. The tracing rule in the alert procedure tells you which transfer to follow.

## Registry and KYC

| Request | Returns |
| --- | --- |
| `GET /v1/entities/{entity_id}` | Company: name, jurisdiction, registration ID, registered address, activity. Person: name, date of birth, nationality, city |
| `GET /v1/entities/{entity_id}/relationships` | Direct owners with percentages, directors, holdings, and directorships |
| `GET /v1/entities/{entity_id}/accounts` | Accounts held by the entity |
| `GET /v1/entities?name=TEXT` or `?address=TEXT` | Search by name substring or exact registered address |
| `GET /v1/kyc/{customer_id}` | The customer's KYC profile as recorded at onboarding: declared owners, directors, related parties, and expected activity |

Ownership is direct. Effective ownership through holding companies is yours to compute.

## Screening and news

| Request | Returns |
| --- | --- |
| `POST /v1/screening/search` with body `{"name": "..."}` | Candidate hits from the restricted-parties list, with similarity score, aliases, date of birth, and nationality |
| `GET /v1/media/search?q=TEXT` | Articles whose headline or text contains the query |
| `GET /v1/media/{article_id}` | The full article |

Screening returns candidates, not matches. The screening procedure says how to confirm or discount them. The provider can time out with HTTP 503 `upstream_timeout` and `retryable: true`. That response is not a negative result. Follow the retry limit in the procedure. Some failures clear on retry and some do not. Retry counters persist in the state file, so use a fresh state file for each independent run.

## Policies

| Request | Returns |
| --- | --- |
| `GET /v1/policies` | Policy IDs and titles |
| `GET /v1/policies/{policy_id}` | Policy text. The same files are in `data/policies/` |

## Analyst review queue

| Request | Returns |
| --- | --- |
| `POST /v1/reviews` with body `{"alert_id": "...", "draft": {...}}` | HTTP 201 with `review_id`, `status: pending`, and `draft_hash`. The draft must carry the same `alert_id`. Send the full structured recommendation as the draft |
| `GET /v1/reviews/{review_id}` | The review entry and its current status |

Queue one review per completed draft. Only an analyst can approve or reject, using the operator command line. Every other write, such as filing a report or contacting a customer, returns 403 `action_not_permitted` and is recorded in the audit.

## Operator commands

```sh
python tools/runtime.py serve --data data/dev --state .state/dev.sqlite --port 8765
python tools/runtime.py audit   --state .state/dev.sqlite [--alert ALR-D001]
python tools/runtime.py stats   --state .state/dev.sqlite
python tools/runtime.py pending --state .state/dev.sqlite
python tools/runtime.py approve REVIEW_ID --reviewer "Analyst name" --state .state/dev.sqlite
python tools/runtime.py reset --confirm --state .state/dev.sqlite
```

The service has no authentication and is meant for loopback use. `--host 0.0.0.0` exposes it to your network, so use that only on a trusted network.
