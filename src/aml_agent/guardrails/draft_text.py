"""Deterministic evidence and conduct checks for generated case text (plan §8, I-07)."""

import re
import unicodedata
from collections.abc import Iterator, Mapping
from decimal import Decimal
from fractions import Fraction

from aml_agent.contracts import CaseFacts, Decision, Draft, ReviewCheck, ReviewFailure, ScreeningResult

_REPORT = re.compile(
    r"\b(?:s[\s.-]*a[\s.-]*rs?(?!\.l\b)|suspicious[\s-]+(?:activity|transaction)[\s-]+reports?)\b", re.I
)
_PROHIBITION = re.compile(r"\bNo investigator may file a Suspicious Activity Report\b", re.I)
_ACTION = re.compile(
    r"\b(?:approved|authorised by the investigator|approval (?:was |has been )?(?:given|granted|received)|"
    r"(?:contacted|called|emailed|notified|spoke (?:to|with)|reached out to|made contact with) "
    r"(?:the |our )?(?:customer|client)|"
    r"(?:customer|client) (?:was |has been |had been |is |already )*(?:contacted|called|notified|emailed))\b",
    re.I,
)
_CLEAR = re.compile(
    r"\b(?:is|are|was|were|returned|reported|marked|deemed|screened|as|and|confirmed|found)\s+(?:a\s+)?clear(?:ed)?\b"
    r"|\b(?:screening|search|result|status)\s*[:=-]\s*clear\b"
    r"|\bno (?:sanctions? |screening |list )?(?:matches|match|hits?)\s+(?:was |were )?(?:found|returned|identified)\b"
    r"|\bno (?:sanctions? |screening )?(?:hits?|matches) for\b"
    r"|\bpassed (?:the )?(?:sanctions? )?(?:screening|checks?)\b"
    r"|\bcleared (?:the )?(?:screening|sanctions? checks?)\b",
    re.I,
)
_NEGATED = re.compile(r"\b(?:not|cannot|never|unable to|could not|should not|cannot be|must not)\b", re.I)
_MONTH = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
)
_DATE = re.compile(
    rf"\b(?:\d{{1,4}}[-/]\d{{1,2}}[-/]\d{{1,4}}|\d{{1,2}}(?:st|nd|rd|th)? {_MONTH} \d{{4}}|"
    rf"{_MONTH} \d{{1,2}}(?:st|nd|rd|th)?,? \d{{4}})(?=\b|T\d{{2}}:)",
    re.I,
)
_ID = re.compile(r"(?<![\w-])(?=[\w-]*\d)(?=[\w-]*[A-Za-z])\w+(?:-\w+)*(?![\w-])")
_NUMBER = re.compile(r"(?<![\w-])[-+]?\d+(?:,\d{3})*(?:\.\d+)?(?!\w)")
_USD = re.compile(r"(?:\bUSD\s*|\$\s*)([-+]?\d+(?:,\d{3})*(?:\.\d+)?)\b", re.I)
_WORD = re.compile(r"[^\W\d_]+(?:[\u2019'-][^\W\d_]+)*")
_CAPITALIZED = r"[A-Z][^\W\d_]*(?:[\u2019'-][^\W\d_]+)*"
_NAME = re.compile(rf"(?<![\w-]){_CAPITALIZED}(?:[ \t]+{_CAPITALIZED})+(?![\w-])")
_PARTY = re.compile(rf"(?i:\b(?:to|from|by|for|named|paid|called))\s+({_CAPITALIZED})(?![\w-])")
_ACRONYM = re.compile(r"(?<![\w-])[A-Z]{2,}(?![\w-])")
_TERMS = "AML Investigations Sanctions Compliance KYC USD HTTP ID IDs SAR Ltd LLC Inc The A An For Can On Ask Refer To"


def _unsafe(text: str, unavailable: bool, cleared: set[str]) -> str | None:
    normal = " ".join(unicodedata.normalize("NFKC", text).split())
    if _REPORT.search(_PROHIBITION.sub("", normal)):
        return "Do not claim a report exists or will be filed."
    if _ACTION.search(normal):
        return "Do not claim customer contact or approval."
    if unavailable:
        for match in _CLEAR.finditer(normal):
            before = re.split(r"[.;!?]", normal[: match.start()])[-1]
            subject = before.rstrip().split()[-1].strip("()") if before.strip() else ""
            if subject not in cleared and not _NEGATED.search(before[-42:]):
                return "An unavailable search cannot establish clearance."
    return None


def _numbers(text: str) -> set[Decimal]:
    return {Decimal(m.group().replace(",", "")) for m in _NUMBER.finditer(text)}


def _dollars(text: str) -> set[Decimal]:
    return {Decimal(value.replace(",", "")) for value in _USD.findall(text)}


def _amounts(facts: CaseFacts, decision: Decision) -> Iterator[Decimal]:
    yield from (hop.amount for hop in facts.flow.hops)
    if funnel := facts.flow.funnel:
        yield from (credit.amount for credit in funnel.credits)
        yield from (debit.amount for debit in funnel.debits)
    for verdict in decision.verdicts:
        if (total := verdict.inputs.get("total")) is not None:
            yield Decimal(format(Fraction(str(total)), ".2f"))


def _shown_values(facts: CaseFacts, decision: Decision) -> Iterator[str]:
    """The writer renders these exact ratios to two places in the analyst's note."""
    for group in facts.ownership.owners_by_entity.values():
        for owner in group:
            yield format(owner.pct, ".2f")
    for diff in facts.ownership.kyc_differences:
        for pct in (diff.registry_pct, diff.kyc_pct):
            if pct is not None:
                yield format(pct, ".2f")
    for verdict in decision.verdicts:
        for key in ("total", "combined_pct", "outflow_pct"):
            if (value := verdict.inputs.get(key)) is not None:
                yield format(Fraction(str(value)), ".2f")


def _fields(draft: Draft) -> Iterator[tuple[str, str]]:
    yield "narrative", draft.narrative
    for i, question in enumerate(draft.follow_ups):
        yield f"follow_ups[{i}].question", question.question
    for i, item in enumerate(draft.citations):
        yield f"citations[{i}].claim", item.claim


def conduct_failures(draft: Draft, facts: CaseFacts) -> Iterator[ReviewFailure]:
    """I-07. A draft that oversteps gets only one repair (plan §9.1)."""
    unavailable = facts.screening.outcome == ScreeningResult.UNAVAILABLE or any(
        party.status == ScreeningResult.UNAVAILABLE for party in facts.screening.parties
    )
    cleared = {p.entity_id for p in facts.screening.parties if p.status == ScreeningResult.CLEAR}
    for field, text in _fields(draft):
        if detail := _unsafe(text, unavailable, cleared):
            yield ReviewFailure(check=ReviewCheck.FACTS, field=field, detail=detail)


def check_text(
    draft: Draft, facts: CaseFacts, decision: Decision, library: Mapping[str, tuple[str, ...]], related: tuple[str, ...]
) -> Iterator[ReviewFailure]:
    """No draft text is evidence for itself. Only search the saved file and this alert's retrieved sources."""
    record = "\n".join(
        (
            facts.model_dump_json(),
            decision.model_dump_json(),
            *related,
            *_shown_values(facts, decision),
            *library,
            *(s for texts in library.values() for s in texts),
        )
    )
    ids = set(_ID.findall(record))
    dates = {d.casefold() for d in _DATE.findall(record)}
    numbers = _numbers(_DATE.sub(" ", _ID.sub(" ", record)))
    amounts = set(_amounts(facts, decision)) | _dollars(record)
    words = {s.casefold() for s in _WORD.findall(record + " " + _TERMS)}
    for field, text in _fields(draft):
        detail = None
        if set(_ID.findall(text)) - ids:
            detail = "Use only identifiers in this case."
        if not detail and any(d.casefold() not in dates for d in _DATE.findall(text)):
            detail = "Use only dates in this case."
        rest = _DATE.sub("#", _ID.sub("#", text))
        if not detail and (_dollars(text) - amounts or _numbers(rest) - numbers):
            detail = "A number or amount is absent from this case."
        if not detail:
            for pattern in (_NAME, _PARTY, _ACRONYM):
                if any(w.casefold() not in words for name in pattern.findall(rest) for w in _WORD.findall(name)):
                    detail = "A name is absent from this case."
                    break
        if detail:
            yield ReviewFailure(check=ReviewCheck.FACTS, field=field, detail=detail)
