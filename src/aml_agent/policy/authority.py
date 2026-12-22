"""Assess the triggering payment under POL-ALERT §4 and §5 using only saved facts."""

from aml_agent.contracts import CaseFacts, DocKind, ReasonCode, Verdict, VerdictStatus
from aml_agent.policy.editions import Parameters


def payee_authority_2025(facts: CaseFacts, parameters: Parameters) -> Verdict:
    return _assess(facts, parameters)


def payee_authority_2026(facts: CaseFacts, parameters: Parameters) -> Verdict:
    return _assess(facts, parameters)


def _assess(facts: CaseFacts, parameters: Parameters) -> Verdict:
    account = facts.flow.credited_account
    invoices = [doc for doc in facts.documents.documents if doc.reading and doc.reading.kind.value == DocKind.INVOICE]
    direct = any(
        doc.reading and any(item.value == account for item in doc.reading.account_numbers) for doc in invoices
    )
    applies = bool(invoices and account and not direct)
    return Verdict(
        code=ReasonCode.PAYEE_AUTHORITY,
        rule_id=f"{parameters.alert_rules}.payee_authority",
        status=VerdictStatus.APPLIES if applies else VerdictStatus.DOES_NOT_APPLY,
        inputs={"credited_account": account, "direct": direct},
        evidence=tuple(hop.source for hop in facts.flow.hops[:1]),
    )
