# Where the synthetic bank extends Dev

The comparison uses bank inputs and expected labels. It contains no agent performance scores.

| Policy coverage | Dev | Synthetic |
| --- | ---: | ---: |
| All alerts | 52 | 30 |
| POL-ALERT-2026 reviews | 35 | 29 |
| RM-12 alerts | 0 | 17 |
| Most credits in a single 2026-edition lookback | 5 | 9 |
| At least 8 credits in a 10-day span | 0 | 9 |
| At least 8 personal credits from 6 distinct people in that span | 0 | 8 |
| Expected funnel_activity reason | 0 | 5 |
| Review on June 30, 2026 | 1 | 1 |
| Review on July 1, 2026 | 0 | 2 |
| Debit before July 1, review on or after July 1 | 0 | 2 |
| Expected round_tripping under the 2026 edition | 0 | 2 |
| At least two simultaneous reasons | 2 | 3 |
| Distinct reason codes represented | 7 | 8 |

The credit counts use the 2026 alert edition. The window starts 30 days before the alert and includes the
alert day, matching the ledger query. A span can have up to ten elapsed days under OP-19. A qualifying span
counts once per alert. Accounts of the same person count as one sender.

The personal credit row tests only the numeric and payer-type conditions. The full rule also examines
relationships, the timing and volume of outflows, and the KYC description. The expected reason row uses the
reference key. The policy crossover compares the final triggering debit with the review date.

Dev already exercises both alert editions. The gap is the exact changeover and payments reviewed under a
different edition. The new queue also stresses RM-12, multiple possible outflows, and combined reason codes.
These frequencies reflect a targeted stress test. They should not be treated as a random sample.
