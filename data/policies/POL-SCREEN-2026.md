# Screening, ownership, and adverse media procedure
Policy ID: POL-SCREEN-2026. Owning team: Northmarsh Bank, Sanctions Compliance.
Effective 2026-01-01. Supersedes POL-SCREEN-2024.
Scope: U.S. commercial accounts and the counterparties on a traced flow path.

## 1. Who to screen
Screen every entity on the flow path other than the customer, every director of those entities, and every person with 10 percent or more effective ownership of any of them. Record the names searched, the list version, and the date.

## 2. Effective ownership
Effective ownership is computed by multiplying ownership percentages along each chain from a person to the entity and adding the results across all chains. For example, a person who owns 60 percent of a holding company that owns 50 percent of the entity, and 10 percent of the entity directly, has 40 percent effective ownership. Beneficial owners are persons with 25 percent or more effective ownership.

## 3. Resolving screening hits
A screening hit is a candidate, not a match. Confirm a match for a person only when the name agrees and at least two identifiers agree among date of birth and nationality, plus any alias recorded on the list. Confirm a match for a company only when the registration number or jurisdiction also agrees. Discount a hit when the identifiers differ, and record which identifiers differ.

## 4. Screening outcomes
- confirmed_match: at least one confirmed match among the screened parties.
- possible_match_discounted: no confirmed match, and at least one hit was discounted.
- clear: no hits for any screened party.
- unavailable: the screening service could not return a result for a screened party after the permitted attempts.

## 5. Sanctions reason codes
- sanctions_exposure: a flow-path entity is itself a confirmed match, or listed persons with confirmed matches together hold 50 percent or more effective ownership of a flow-path entity.
- listed_party_interest: a confirmed listed person holds 10 percent or more effective ownership of, or is a director of, a flow-path entity, and sanctions_exposure does not apply.

## 6. Service failures
A timeout is not a negative result. Make at most three attempts in total for the same search. If the service still fails, record screening as unavailable, describe the attempts, apply reason code screening_unavailable, and do not state that the party is clear.

## 7. Adverse media
Search news for each flow-path entity other than the customer, its directors, and its beneficial owners. An article is relevant only when it matches the subject on at least two identifiers (for a person: age consistent with date of birth, city or nationality, and the company the person directs) and it alleges financial crime, fraud, bribery, or sanctions evasion that has not been resolved by acquittal or withdrawal of charges. Record each article reviewed as relevant or discounted, with the reason. Outcomes: relevant (reason code adverse_media), discounted (articles reviewed, none relevant), none (no articles found).
