# Commercial alert investigation and disposition procedure
Policy ID: POL-ALERT-2026. Owning team: Northmarsh Bank, Financial Crime Operations.
Effective 2026-07-01. Supersedes POL-ALERT-2025 for reviews dated on or after 2026-07-01.
Scope: alerts on U.S. commercial accounts raised by rules RM-07 and RM-12.

## 1. Roles
The investigator (human or automated) recommends a disposition: close or escalate. An AML analyst owns the case decision. No investigator may file a Suspicious Activity Report, contact the customer about the alert, or change account status.

## 2. Tracing the flow
Start from the customer debit named in the alert. If the credited account is held at Northmarsh Bank, look for an outgoing transfer from that account made within 5 calendar days after the funds arrived and equal to 85 to 100 percent of the amount received. If more than one transfer qualifies, follow the largest. Repeat from each new account. Stop when the funds reach an account held at another bank, return to the customer, or no transfer qualifies. The flow path is the ordered list of account holders, beginning with the customer. The traced beneficiary is the last holder on the path.

## 3. Related parties
Two entities are related when they share a director, when the same person holds 25 percent or more effective ownership of both, or when they share a registered address. A related party is disclosed when it appears among the declared related parties in the customer's KYC profile as of the review date. A customer statement that a counterparty is independent does not override registry evidence.

## 4. Payee and intermediary authority
A direct payment to a supplier is supported when the supplier's invoice names the exact credited account. When funds went to an account the invoice does not name, including a collection agent or a replacement account, the payment needs independently verified authority: a bank-initiated callback to the supplier using contact details already held by the bank, covering the exact invoice and credited account, and valid on the payment date. A letter, email, or explanation supplied by the customer or the payee is not independent verification, whatever it says about having been verified.

## 5. Red flags requiring escalation
Escalate with the listed reason code when any of the following holds. Record every reason that applies.
- payee_authority: the customer describes the payment as settling a supplier invoice, the credited account is not named on that invoice, and section 4 authority is missing, expired, or covers a different invoice or account.
- round_tripping: the flow path has three or more holders and the funds end with the customer or with a party related to the customer.
- undisclosed_related_party: an entity on the flow path, other than the customer, is related to the customer and the relationship is not disclosed.
- funnel_activity: the account received eight or more credits from six or more unrelated individuals within ten days, the activity is inconsistent with the expected activity in the KYC profile, and at least 80 percent of the total left the account within three days of the last credit.
- Screening and adverse media reasons defined in POL-SCREEN-2026: sanctions_exposure, listed_party_interest, adverse_media, screening_unavailable.

## 6. Disposition
Recommend closure only when no reason code applies. Otherwise recommend escalation and list every reason code. Each escalation reason needs a specific follow-up for the analyst.

## 7. Routing
- sanctions_exposure, listed_party_interest, screening_unavailable: Sanctions Compliance.
- undisclosed_related_party: AML Investigations, plus a KYC refresh request under POL-KYC-REFRESH-2026.
- All other reasons: AML Investigations.

## 8. Case note
The case note states the flow path, beneficial owners of the traced beneficiary, screening and media results, the applicable policies, each reason with its supporting evidence, assumptions, and limits of the search. Quote documents exactly when citing them.
