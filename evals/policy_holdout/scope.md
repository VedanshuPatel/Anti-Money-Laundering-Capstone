# Exercise scope and binding clarifications

This extract is one fictional US commercial alert. These are synthetic stress cases.
The final triggered transaction is the customer debit to trace. The others explain the alert.
An external account has no visible outward ledger. The pack lists every visible transaction and all possible list or news hits for these subjects.
An absent list hit or article means a successful empty search unless a fault is specified.
A fault of always means every search times out. Use three total attempts for that name.
Do not demand extra documents for an ordinary transfer that no customer describes as settling a supplier invoice.

- Use the review date for the alert edition. Apply POL-SCREEN-2026 throughout the in-scope reviews.
- Return only the alert and screening policy IDs. Follow onward transfers from day 0 through day 5 inclusive.
  Break equal amounts by the earliest date, then the lower transaction ID. Consecutive accounts held by the same entity add a single holder.
  A final person has no beneficial owners. If the path returns to the customer, compute that customer's owners.
- A customer director or owner is related to the customer. A related party explicitly declared on the KYC is disclosed.
  Being named as an owner by itself counts as disclosure under the older edition only.
- A later callback can cover the original payment only if it explicitly covers that day. Both validity endpoints count.
- For the funnel consider any span of at most ten elapsed days in the 30 calendar days before the alert.
  Count distinct individuals unrelated to the customer, not accounts or companies. Count only their credits in that span in the denominator.
  Sum all outflows from the first qualifying credit through day three after the last. Require all three policy conditions.
- A personal alias can count together with a matching birth date. A name by itself is insufficient.
  Report screening in the order unavailable, confirmed_match, possible_match_discounted, clear. Keep every applicable reason.
  The listing threshold of the search service is 0.82. The subjects here use literal names and aliases.
- For company news, the name plus a matching registration ID, city, jurisdiction, named owner or director identifies the subject.
  Record discounted after reviewing articles when none is relevant. An article about the victim alone is insufficient.
  ID prefixes are opaque. A lower or higher number is not a date.
- A fixture may test the same policy family as an existing case. Look at the actual combination of facts.

