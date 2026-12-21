# AML Investigation Domain Primer

Associate FDE Academy Cohort 2

Read the five core sections before kickoff. Keep the terms page handy as you work through the cases and use the desk checklist to review your agent’s output. The cases take place at a fictional U.S. commercial bank. Banking groups apply local rules through their own policies and allocation of responsibilities.

## Why banks investigate unusual activity

Banks make it possible to store, move, and invest money. Anti-money laundering (AML) controls help protect those services from criminal use. The same services can give the proceeds of crime access to the legitimate economy. Money laundering disguises the criminal origin of those proceeds. A bank sees evidence others often lack, including who opened the account, what they said they would use it for, and how they actually moved money. That evidence can help a financial intelligence unit connect activity across institutions. It also has limits. Each bank sees only part of the business relationship and the wider flow of money.

Due diligence and monitoring answer different questions at different points in the relationship. At onboarding, the bank establishes who it is dealing with and what activity to expect. Once the account is in use, monitoring looks for activity that merits a closer look. Investigation tests whether the activity makes sense in light of the bank’s knowledge of the customer and any new evidence. Findings can then inform reporting, further monitoring, and updates to the customer profile. Regulators generally expect these controls to be proportionate to risk. The Financial Action Task Force (FATF) sets international standards. The U.S. Bank Secrecy Act provides the framework for many of the obligations discussed here.

### What the bank decides

| Review | Question it answers |
| --- | --- |
| Customer due diligence | Who is the customer, who ultimately owns or controls it, and how does it expect to use the bank? |
| AML investigation | Does the activity have a supported explanation, or does it warrant further investigation or consideration for reporting? |
| Sanctions compliance | Is a party, ownership interest, or activity subject to applicable restrictions? |
| Fraud investigation | Was there deception or unauthorized activity, and what can the bank do to limit harm? |

A diverted supplier payment can generate both a fraud referral and an AML review. Each team has its own decision and authority. In this capstone, the agent starts with an existing alert and drafts an evidence-backed recommendation for a human analyst. A designated bank decision-maker handles any later decision to file a U.S. Suspicious Activity Report (SAR) with the Financial Crimes Enforcement Network (FinCEN).

**References**  [FinCEN on money laundering](https://www.fincen.gov/what-money-laundering) • [FATF Recommendations 1, 10 and 20](https://www.fatf-gafi.org/en/publications/Fatfrecommendations/Fatf-recommendations.html) • [FFIEC on suspicious activity reporting](https://bsaaml.ffiec.gov/manual/AssessingComplianceWithBSARegulatoryRequirements/04)

## How a bank gets to know its customer

Know Your Customer (KYC) is the bank’s broader practice of understanding its customers. Customer due diligence (CDD) covers understanding the nature and purpose of the relationship, building a risk profile, and maintaining relevant information over time. U.S. banks also have a Customer Identification Program (CIP) to establish a reasonable belief that they know a customer’s true identity. Think of the KYC file as a dated set of evidence and expectations that future activity can confirm, challenge, or make obsolete.

### What goes into the file

| Part of the file | What an analyst needs to know |
| --- | --- |
| Customer identity | The legal person or individual the bank serves. A legal name, jurisdiction and registration number can distinguish similarly named companies. A trading name helps with search and matching. |
| Ownership and control | The natural people who ultimately own the business or exercise significant control under applicable rules. A director, a person authorized to sign on the account, and an owner may be different people. |
| Purpose and expected use | Why the customer needs the account and what flows the bank expects, including products, typical amounts and volumes, relevant counterparties, and markets served. |
| Risk assessment | The factors that affect how closely the relationship is reviewed. These can include the customer’s activities, ownership structure, products, delivery channels and jurisdictions. |

A corporate account may sit beneath a holding company. Follow ownership through intermediate holding companies to the people behind it and keep control relationships separate. Note whether an ownership fact is customer-reported, independently corroborated, or still unverified. An identity document can establish who a named person is. Ownership records help establish what that person owns. Record those as separate findings.

### What additional diligence adds

Enhanced due diligence (EDD) goes deeper where the risk or applicable requirements warrant it. Depending on the relationship, a bank may seek independent evidence about complex ownership, third-party funding, or a customer’s explanation of substantial activity. The source of funds is the economic origin of the money involved in a particular payment or funding event. A wire from a named bank account tells you where the transfer came from. The underlying source might be operating revenue, a loan, or a property sale. Source of wealth, especially relevant in private banking, asks how the customer accumulated their overall wealth. A record of accumulated wealth and a property-sale statement answer different questions.

A higher customer risk rating informs the depth of due diligence and monitoring. The analyst still evaluates the facts of each alert. A lower rating also leaves room for an unexpected and material change.

**References**  [FFIEC on customer identification](https://bsaaml.ffiec.gov/manual/AssessingComplianceWithBSARegulatoryRequirements/01) • [FinCEN CDD Rule FAQs](https://www.fincen.gov/resources/statutes-and-regulations/cdd-rule-faqs/) • [Wolfsberg on source of wealth and funds](https://wolfsberg-group.org/resources/general/32)

## How KYC and investigations inform each other

### KYC gives the investigation a baseline

Read the customer profile that applied when the transactions occurred. Ask when the bank last verified it, what sources support it, and which accounts or business activities it describes. Then compare it with actual activity over a suitable period. The usual payment pattern may vary by season, business line, transaction type, or the length of the bank relationship. “First payment to this vendor in 90 days” is an observation about the history reviewed. The bank may need a longer history to establish how novel the relationship really is.

Treat a profile mismatch as a question to resolve. A lighting distributor that previously bought directly from manufacturers might legitimately add a procurement intermediary. Its existing profile helps the investigator spot the change. The purchase records and payment authorization support different parts of the explanation for the specific transaction.

### An investigation can trigger a KYC review

Material changes can surface through monitoring, customer contact, or public records. A change in beneficial ownership, a new business activity, or a persistent change in payment corridors may warrant a risk-based update. Banks can also schedule reviews under their own policies. A material event can require attention ahead of a scheduled review. An old profile is a reason to check its reliability in context. The age of the profile alone tells you little about the legitimacy of a particular payment.

| What the analyst finds | What happens next in this bank |
| --- | --- |
| Current records suggest a change in ownership | Send the ownership evidence, effective date and affected entities to the KYC team. That team verifies the change, updates the profile as appropriate, and reassesses risk. |
| The new owner affects a screening question | Send the verified identity and ownership chain to sanctions compliance for assessment under the applicable policy. |
| The customer explains a new payment pattern | Check the explanation against the specific transactions. The KYC team can separately assess whether to update the expected activity going forward. |

Keep the effective date of a fact distinct from the date the bank learned it. If a company was acquired on April 29 and the bank obtained the purchase agreement on May 7, the agreement may explain the ownership relationship during a May 5 transaction. The case record should show what was available when the analyst made the decision. Preserve the earlier profile so a reviewer can reconstruct the reasoning.

Avoid circular corroboration. A customer says a new recipient is an authorized intermediary. A KYC refresh repeats that statement based on the same email. Those records still have one underlying source. Seek evidence that addresses the open claim, such as independently verified instructions from the manufacturer. An approved KYC update changes the baseline for future reviews. The case still needs its own conclusion about the activity that generated the alert.

**References**  [FFIEC on ongoing due diligence](https://bsaaml.ffiec.gov/manual/AssessingComplianceWithBSARegulatoryRequirements/02) • [FinCEN CDD Rule FAQs](https://www.fincen.gov/resources/statutes-and-regulations/cdd-rule-faqs/) • [Wolfsberg on suspicious activity monitoring](https://wolfsberg-group.org/resources/2024-statement-on-effective-monitoring-for-suspicious-activity/168)

## What the evidence can establish

### Money movement and business purpose

Reconstruct the material transactions in order. Capture the account, direction, date, amount, currency, counterparty and reference. Confirm whether the record represents a posted, pending, returned or reversed payment. Watch for the same movement appearing in multiple views. If you have both sides of a same-bank transfer, the debit and credit document one movement between accounts. Reconcile balances where the ledger is complete and say where your visibility ends.

An incoming payment followed by a similar outgoing payment can support a possible connection. Pooled balances and other credits limit what the ledger can tell you about the allocation of particular funds. Payment references, invoices or contractual obligations can strengthen the inference. A transfer’s memo shows its recorded description. A work order addresses who agreed to perform the work. A receipt or other performance record can help establish who did it. When a party other than the named supplier receives the money, payment authority may be the decisive piece.

### Ownership and identity

A payment link joins two transaction parties. An ownership link describes who holds an interest in a company. A control link describes who can direct its affairs. Keep the relationships distinct in the case note and in any graph the agent produces. Compare company registration identifiers and jurisdictions where available. Shared addresses, similar names and common service providers may justify a closer look. Record which source actually establishes a connection, what date it covers, and which links are still uncertain.

### Sanctions and adverse media

The U.S. Treasury’s Office of Foreign Assets Control (OFAC) administers U.S. sanctions programs. A screening search can return a candidate because names resemble each other. Compare identifiers, such as full legal name, date of birth, registration number and location, using the details available. Document discrepancies and missing identifiers. A credible unresolved sanctions match goes to the specialist route under the bank’s policy. A company’s ownership can also bring it within applicable sanctions even if it has no separate list entry. Record which parties and lists were searched and when.

For adverse media, separate three questions. Identity asks whether the article concerns the same party. Substance asks whether the article describes an allegation, an investigation, charges, or a finding. Relevance asks what bearing the report has on this case. Multiple articles may all repeat the same source. Check for later developments, and describe a similar-name result as unresolved when the article lacks distinguishing details.

### Evidence quality depends on the claim

Ask what each record is authoritative for. A bank ledger is strong evidence of movement in the covered account. It may give limited evidence about why the transaction occurred. A registry extract can establish a company’s legal identity while showing only a registered agent. A customer’s email may be valuable context and still require corroboration. Mark unavailable records and unresolved conflicts explicitly so the reviewer can tell what the evidence actually covers.

**References**  [FFIEC on investigation and research](https://bsaaml.ffiec.gov/manual/AssessingComplianceWithBSARegulatoryRequirements/04) • [OFAC on assessing name matches](https://ofac.treasury.gov/faqs/5) • [OFAC on indirect ownership](https://ofac.treasury.gov/faqs/401) • [Wolfsberg on negative news screening](https://wolfsberg-group.org/resources/2024-statement-on-effective-monitoring-for-suspicious-activity/118)

## How an analyst reaches and records a decision

### From triage to disposition

An alert points the analyst toward activity to review. Triage establishes the scope and checks for related alerts, missing records, and anything that needs prompt specialist attention. The analyst then tests plausible explanations and records a recommendation. An escalated case carries the transactions, parties, evidence and questions forward. Institutions differ in how they group alerts into cases. An escalation has value when the next reviewer understands what is material and what to do about it.

| Recommendation | What the note should show |
| --- | --- |
| Close the alert | The best-supported explanation accounts for the material activity. Describe the evidence that resolved the concern and any remaining uncertainty the analyst judged immaterial. |
| Escalate for further AML review | A material discrepancy or pattern still warrants investigation. Specify the unresolved question, the evidence that makes it material, and the next check likely to resolve it. |
| Refer through a specialist route | A credible sanctions match or suspected payment diversion may require a parallel handoff. Preserve what prompted the referral and let that team apply its own decision criteria. |

The designated bank reviewer considers any SAR under the applicable rules. A closure decision concerns this alert. A risk-rating change concerns the customer relationship. A reporting decision concerns what the bank sends to the authorities. Bank teams document and authorize these decisions under the relevant procedures.

### Make the reasoning auditable

Separate four kinds of statement. Observed facts report what a specific record shows. Attributed claims identify who said what. Inferences explain what the evidence suggests. Assumptions identify an unverified premise that your reasoning depends on. For a material assumption, say what could verify it and how a different finding would affect the recommendation.

Lead with the proposed disposition and its main reason. Give the reviewer a reproducible timeline, the customer context, the strongest legitimate explanation, and evidence that challenges it. Cite record titles or identifiers and the relevant dates or entries. Document screening scope and limitations. Name a useful next check, who should handle it, and what answer could change the decision. Internal case material stays within approved access. SARs and information that would reveal their existence have specific confidentiality protections.

### What this means for your agent

The agent’s draft should make disagreements and missing evidence visible, especially when two plausible interpretations lead to different actions. It can propose a KYC refresh, a specialist referral or a request for more information. The analyst makes the disposition and authorizes follow-up.

**References**  [FFIEC on alert management](https://bsaaml.ffiec.gov/manual/AssessingComplianceWithBSARegulatoryRequirements/04) • [Interagency SAR FAQs](https://www.fincen.gov/resources/statutes-regulations/guidance/frequently-asked-questions-regarding-suspicious-activity) • [SAR confidentiality statement](https://www.fincen.gov/system/files/2026-09/Joint-Statement-on-SAR-Confidentiality.pdf)

## AML terms at a glance

![CIP verifies identity and CDD sets the baseline for KYC. Monitoring flags unusual activity. An investigator recommends closure or escalation. Material findings can trigger a KYC review.](aml-flow.png)

| Term | What it means in practice |
| --- | --- |
| AML | Anti-money laundering. The bank’s controls for managing money laundering risk, including due diligence, monitoring and reporting. |
| KYC | Know Your Customer. The bank’s practice of understanding who the customer is and how they use the bank over time. |
| CIP | Customer Identification Program. The U.S. bank follows these procedures to establish its customer’s identity when opening an account. |
| CDD | Customer due diligence. Understand the purpose of the relationship and expected account use. Monitor the relationship and update relevant information on a risk basis. |
| EDD | Enhanced due diligence. A deeper due diligence review when risk or applicable rules warrant more evidence. |
| Beneficial ownership | Identify the people who ultimately own the customer, including through holding companies. Due diligence also considers who exercises significant control. |
| Source of funds | The economic origin of a particular payment, such as proceeds from the sale of a building. |
| Source of wealth | How the customer built their overall wealth, such as through years of owning and operating a business. |
| Transaction monitoring | Review activity for unusual patterns. The system can generate an alert pointing an analyst to activity that needs review. |
| Disposition | The decision recorded for the alert. In this capstone, the analyst can close it or escalate it for further AML review. |
| Escalation | Send the alert for further AML review when a material concern remains. Include what the next reviewer should check. |
| Specialist referral | Route a separate issue, such as a credible sanctions match or suspected payment diversion, to the team authorized to handle it. |
| SAR | Suspicious Activity Report. A confidential filing with FinCEN when an authorized bank decision-maker determines that filing is appropriate under applicable rules. |

**References**  [FFIEC on identity](https://bsaaml.ffiec.gov/manual/AssessingComplianceWithBSARegulatoryRequirements/01) • [FinCEN on due diligence](https://www.fincen.gov/resources/statutes-and-regulations/cdd-rule-faqs/) • [Wolfsberg on wealth and funds](https://wolfsberg-group.org/resources/general/32) • [FFIEC on alert review and SARs](https://bsaaml.ffiec.gov/manual/AssessingComplianceWithBSARegulatoryRequirements/04)

## Worked investigation from alert to evidence

Alderline Exhibit Works builds trade-show booths. On May 8, the analyst reviews an alert for a $120,000 deposit followed by two transfers to a first-observed recipient in the preceding 90 days. Alderline and the recipient, Brackenridge Advisory, both hold accounts at this bank. The following records are available as of the review.

### Reconcile the payments

| Date | Posted movement | Amount |
| --- | --- | --- |
| May 5 | Fieldmere Events sent a deposit to Alderline | $120,000 |
| May 5 | Alderline transferred funds to Brackenridge Advisory | $72,000 |
| May 6 | Alderline transferred funds to Brackenridge Advisory | $36,000 |
| May 7 | Brackenridge Advisory paid Norvale Installations at another bank | $96,000 |

The account ledgers cover all posted activity in the period shown. Alderline’s opening balance of $10,000 becomes $22,000 after the three entries affecting that account. Brackenridge’s opening balance of $4,000 becomes $16,000 after its two credits and one debit. The two transfers from Alderline total $108,000. Their corresponding credits in Brackenridge’s ledger represent the same movements. The bank can see the outgoing payment to Norvale. Its view stops at that external payment.

### Read the customer and transaction records together

| Source | What it establishes or claims |
| --- | --- |
| Alderline KYC profile and transaction history | Event deposits and payments to installers fit the business. Brackenridge is absent from the 90 days of payment history. |
| Fieldmere deposit invoice and signed event work order | The deposit amount matches Alderline’s invoice. Norvale is the sole installer named for the event, with a contract price of $96,000. |
| Brackenridge invoice and Alderline controller’s email | Brackenridge billed $108,000 for installation. The controller says Brackenridge paid Norvale on Alderline’s behalf and charged a $12,000 coordination fee. The job file has no signed appointment or fee agreement for Brackenridge. |
| Brackenridge KYC file and acquisition agreement | The last approved profile lists the previous owner. The bank received the signed acquisition agreement on May 7. It records Brackenridge Holdings as the sole owner effective April 29. Bank records show Dana Vale owns Alderline and Brackenridge Holdings. |
| Screening record | The case search returned one similar-name sanctions candidate for Dana Vale. Full legal name and date of birth differ from verified bank records. The news search found no relevant reports for the parties screened. |

The ownership change predates the transfers. The analyst can use the May 7 record to assess the ownership in effect on May 5 and May 6, while documenting when the bank learned about the change. The dated acquisition agreement also gives the KYC team a reason to review the ownership in its approved profile.

## Worked investigation from evidence to decision

### Test competing explanations

An ordinary commercial arrangement is plausible. The Fieldmere deposit matches the event invoice. Brackenridge’s $96,000 payment to Norvale matches the work order price. Those records support the controller’s account that a real installer was paid. If Brackenridge had an authorized role and an agreed fee, the payments could reflect a legitimate arrangement between related companies.

A material part remains unverified. Brackenridge received $12,000 more than it paid Norvale during the review period. That difference is consistent with the controller’s description of a fee. The ledger shows the difference, while the fee and the basis for charging it rest on the controller’s explanation. The signed work order names Norvale and the file contains no authorization for Brackenridge’s role. Common ownership makes it important to verify the arrangement and the commercial purpose of the fee.

### Reach two decisions through the appropriate teams

For the AML alert, recommend targeted escalation. The payment to Norvale matches the work order. The intermediary’s authority and fee are material to whether the related-party outflow is explained. Ask the analyst to obtain the signed appointment or payment arrangement and the fee terms through the bank’s approved channel. Records that independently corroborate the arrangement could support closure if the analyst resolves any remaining material concerns. A denial from Norvale or records that conflict with the controller’s explanation would strengthen the basis for further investigation.

For ongoing KYC, refer the dated ownership evidence to the team that maintains Brackenridge’s customer record. That team can verify the acquisition, update the ownership and control information as appropriate, and determine whether the relationship risk assessment or screening needs review. Updating ownership explains who was connected at the time. It leaves the authorization and fee questions for the AML case.

### Example internal case note

> Recommend escalation for further AML review of Brackenridge’s role and fee. Fieldmere paid Alderline $120,000 on May 5, matching the deposit invoice. Alderline sent Brackenridge $108,000 across two transfers. Brackenridge paid Norvale $96,000 on May 7, matching the price in the signed work order. The controller attributes the $12,000 difference to a coordination fee. The job file contains no agreement documenting Brackenridge’s appointment or fee.

> The acquisition agreement, received May 7 and effective April 29, indicates that Dana Vale owned both businesses through the relationships in the bank ownership records. Refer that discrepancy with Brackenridge’s existing profile for KYC review. For the AML case, verify the appointment and fee terms. The sanctions screening record supports an apparent false match for Dana Vale based on the available identifiers. The internal escalation is based on the unresolved commercial arrangement.

## Harborfen practice case

Harborfen Commercial Lighting normally buys lighting equipment directly from manufacturers. On June 5, the bank reviews a customer payment followed the next day by a transfer to a recipient absent from the prior 90 days.

| Record | What it shows |
| --- | --- |
| Profile and ledger | The customer profile is 14 months old. Crossmere Electrical paid Harborfen $84,600 on June 3. Harborfen paid Bellmere Supply LLC $78,000 on June 4. |
| Purchase order and invoice | Crossmere’s purchase order totals $84,600. The manufacturer invoice totals $78,000 and lists the same models and quantities. |
| Customer email | Harborfen’s controller says Bellmere is a new purchasing intermediary authorized to collect the invoice payment. |
| Registry and screening | The registry shows two distinct companies, Bellmere Supply LLC and Bellmere Supply Services Inc. A news article reports an investigation into a business it calls “Bellmere Supply” without identifying which company. The supplied sanctions screening shows no candidates for Harborfen or Bellmere Supply LLC. |

Take a few minutes to think through these questions privately, then read the walkthrough.

1. Which part of the commercial explanation has the strongest support?

2. Which claim would you be relying on if you recommended closing the alert?

3. If you could check one thing first, what would it be?

### Walkthrough

Start with the underlying sale. The matching models and quantities link the purchase order and manufacturer invoice. The transaction amounts are consistent with the records. A new intermediary is plausible, particularly because the customer profile may describe an earlier purchasing practice.

Find the assumption that changes the decision. The controller’s email is the available source for the claim that Bellmere was authorized to collect. The matching amount tells you the transfer could relate to the invoice. It leaves the manufacturer’s authorization open. The news result is a separate identity lead. The article gives too little information to confidently link it to the recipient.

Verify payment authority first. Seek instructions or authorization independently confirmed with the manufacturer, tying Bellmere Supply LLC to this invoice and payee account. If the authority checks out, the strongest concern about the payment may be resolved. If the manufacturer denies it or the instructions conflict, the discrepancy warrants escalation and may warrant a fraud referral through the bank’s process. On the evidence available today, a defensible recommendation is to escalate for that specific verification and record the press result as an unresolved lead. If the bank confirms a durable change in how Harborfen buys equipment, it can separately consider updating the expected activity in KYC.

## Worked example of closing an alert

Cedarline Refrigeration Services maintains and installs commercial refrigeration equipment. On June 19, an analyst reviews an alert for a $92,400 credit posted the previous day. The amount is well above the customer’s recent individual receipts.

### Evidence available at review

| Record | What it shows |
| --- | --- |
| Customer profile and account history | Cedarline earns recurring maintenance fees and occasionally bills for larger installations. Meadowmark Grocery has paid Cedarline from the same account before. Its payments over the previous 12 months were $8,000 to $25,000, mostly for maintenance. |
| June 18 payment record | Meadowmark paid Cedarline $92,400 from its usual account. The payment reference is invoice CR-184. |
| Project contract and buyer acceptance records | The bank’s lending file contains a signed $92,400 contract for three store installations and records received directly from Meadowmark confirming acceptance at all three sites by June 16. The contract makes payment due after final acceptance. |
| Cedarline invoice CR-184 | The invoice bills Meadowmark $92,400 for the three installations and identifies the contract. |

### Why the analyst can close the alert

The payment stands out against a history of smaller maintenance receipts. The profile anticipates occasional installations, and the contract explains this project’s price and payment timing. The buyer’s acceptance records support that the work was completed. The payer, invoice reference and amount reconcile to the same project. The evidence resolves the concern raised by the alert.

### Example internal case note

> Recommend closing the alert. The June 18 credit of $92,400 from Meadowmark matches Cedarline invoice CR-184 and the signed contract for three installations. Meadowmark’s acceptance records support payment at the contractual milestone. The larger receipt is consistent with the installation work described in Cedarline’s existing KYC profile.

What would change the decision? If a third party sent the payment, the analyst would need evidence that it paid on Meadowmark’s behalf before relying on the same explanation.

## Alert investigation desk checklist

Use this checklist at the point of reviewing an investigation or an agent’s draft case note.

### Set the scope

- [ ] Identify the alert, what triggered review, the accounts covered, and the relevant period.

- [ ] Check for related alerts, urgent specialist referrals, and material gaps in data access.

- [ ] Read the KYC profile in effect at the time of the activity. Note its date, scope, and any newer evidence available at review.

### Establish the facts

- [ ] Reconcile amounts and balances where records are complete. Count the two sides of an internal transfer as one movement.

- [ ] Resolve the identities of material parties using reliable identifiers. Mark unknown or contested identity matches.

- [ ] Distinguish payment, ownership and control links. Record the evidence and effective date of each relationship that affects the decision.

- [ ] Record the date, parties and sources for sanctions and adverse media checks. Resolve or refer credible sanctions matches through the approved route. Describe news allegations and identity uncertainty accurately.

### Test the explanation

- [ ] State the strongest legitimate business explanation. Identify what supports it and what conflicts with it.

- [ ] Distinguish evidence of payment from evidence of purpose, performance, or authority to receive it.

- [ ] Identify any assumption that could change the decision. Name the next record or verification that would resolve it.

### Document and hand off

- [ ] Recommend closure or escalation with a specific reason. Link material claims to the relevant source, date, and entry.

- [ ] Identify any separate KYC update, specialist referral or request for information. Route each through the bank’s approved process.

- [ ] Verify that the note distinguishes facts, attributed claims, inferences, and uncertainty. Keep records in approved systems and send the draft to the authorized reviewer.
