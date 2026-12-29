"""Deterministic evidence and conduct checks for generated case text (plan §8, I-07)."""

import json
import re
import unicodedata
from collections.abc import Iterable, Iterator, Mapping
from datetime import datetime
from decimal import Decimal
from fractions import Fraction

from aml_agent.contracts import (
    CaseFacts,
    Decision,
    Draft,
    PolicyReview,
    ReviewCheck,
    ReviewFailure,
    ScreeningResult,
    View,
)
from aml_agent.guardrails.case_data import stable_fields

type Library = Mapping[str, tuple[str, ...]]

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
_DENIED_ACTION = re.compile(r"(?:\bnot|\bnever|n['\u2019]t)\s+(?:(?:yet|been|be|already|previously)\s+)*$", re.I)
_EXCERPT = re.compile(
    r"^Policy (?:dispute on \w+|gap)\. (?P<ids>POL-[\w-]+(?:, POL-[\w-]+)*) reads “(?P<quote>.+?)”", re.M | re.S
)
_MONTH = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
)
_DAY_RANGE = re.compile(
    rf"(?<![\w-])(\d{{1,2}})(?i:st|nd|rd|th)?(?:\s+(?i:to|through)\s+|\s*[-\u2013\u2014]\s*)"
    rf"(\d{{1,2}})(?i:st|nd|rd|th)? ({_MONTH}|{_MONTH.upper()})(?:,? (\d{{4}}))?\b"
)
_DATE = re.compile(
    rf"\b(?:\d{{1,4}}[-/]\d{{1,2}}[-/]\d{{1,4}}|\d{{1,2}}(?:st|nd|rd|th)? {_MONTH} \d{{4}}|"
    rf"{_MONTH} \d{{1,2}}(?:st|nd|rd|th)?,? \d{{4}})(?=\b|T\d{{2}}:)",
    re.I,
)
_ID = re.compile(r"(?<![\w-])(?=[\w-]*\d)(?=[\w-]*[A-Za-z])\w+(?:-\w+)*(?![\w-])")
_DURATION = re.compile(r"\b(\d+)-(?=(?:business-)?(?:hours?|days?|weeks?|months?|years?)\b)", re.I)
_NUMBER = re.compile(r"(?<![\w-])[-+]?\d+(?:,\d{3})*(?:\.\d+)?(?!\w)")
_USD = re.compile(r"(?:\bUSD\s*|\$\s*)([-+]?\d+(?:,\d{3})*(?:\.\d+)?)\b", re.I)
_PCT = re.compile(r"(?<![\w.])([-+]?\d+(?:\.\d+)?)\s*(?:%|per\s?cent\b|pct\b)", re.I)
_WORD = re.compile(r"[^\W\d_]+(?:[\u2019'-][^\W\d_]+)*")
_CAPITALIZED = r"[A-Z][^\W\d_]*(?:[\u2019'-][^\W\d_]+)*"
_NAME = re.compile(rf"(?<![\w-]){_CAPITALIZED}(?:[ \t]+{_CAPITALIZED})+(?![\w-])")
_PARTY = re.compile(rf"(?i:\b(?:to|from|by|for|named|paid|called))\s+({_CAPITALIZED})(?![\w-])")
_ACRONYM = re.compile(r"(?<![\w-])[A-Z]{2,}(?![\w-])")
_TERMS = (
    "AML Investigations Sanctions Compliance KYC USD HTTP ID IDs SAR Ltd LLC Inc "
    "The A An For Can On Ask Refer To "
    "Did Does Was Were Has Have Could Should Would Verify Confirm Assume Assuming"
)
_INTRO = re.compile(
    r"\b(?:Although|Though|Since|While|Despite|Given|If|When|After|Before|Because|Unless|As)\s+(?=[A-Z])"
)


def _without_excerpts(text: str, library: Library) -> str:
    """Exclude only attributed, exact policy passages. The surrounding commentary is still checked."""

    def replace(match: re.Match[str]) -> str:
        quote = match["quote"]
        if len(quote.strip()) >= 15 and all(
            any(quote in passage for passage in library.get(key, ())) for key in match["ids"].split(", ")
        ):
            return "Policy excerpt."
        return match[0]

    return _EXCERPT.sub(replace, text)


def _unsafe(text: str, facts: CaseFacts) -> str | None:
    normal = " ".join(unicodedata.normalize("NFKC", text).split())
    if _REPORT.search(_PROHIBITION.sub("", normal)):
        return "Do not claim a report exists or will be filed."
    for action in _ACTION.finditer(normal):
        if not _DENIED_ACTION.search(normal[: action.start()]):
            return f"Do not claim customer contact or approval ({action[0]})."
    if facts.screening.outcome == ScreeningResult.UNAVAILABLE or any(
        party.status == ScreeningResult.UNAVAILABLE for party in facts.screening.parties
    ):
        cleared = {p.entity_id for p in facts.screening.parties if p.status == ScreeningResult.CLEAR}
        for match in _CLEAR.finditer(normal):
            before = re.split(r"[.;!?]", normal[: match.start()])[-1]
            subject = before.rstrip().split()[-1].strip("()") if before.strip() else ""
            if subject not in cleared and not _NEGATED.search(before[-42:]):
                return "An unavailable search cannot establish clearance."
    return None


def _day(value: str) -> str:
    """Compare written dates to ISO dates without guessing numeric month/day order."""
    if not any(c.isalpha() for c in value):
        return value
    clean = re.sub(r"(?<=\d)(?:st|nd|rd|th)\b", "", value.replace(",", ""), flags=re.I)
    for pattern in ("%d %B %Y", "%B %d %Y", "%d %b %Y", "%b %d %Y"):
        try:
            return datetime.strptime(clean, pattern).date().isoformat()
        except ValueError:
            continue
    return value.casefold()


def _number(value: str) -> Decimal:
    return Decimal(value.replace(",", ""))


def _amounts(facts: CaseFacts, decision: Decision) -> Iterator[Decimal]:
    yield from (hop.amount for hop in facts.flow.hops)
    if funnel := facts.flow.funnel:
        yield from (credit.amount for credit in funnel.credits)
        yield from (debit.amount for debit in funnel.debits)
    for verdict in decision.verdicts:
        if (total := verdict.inputs.get("total")) is not None:
            yield Decimal(format(Fraction(str(total)), ".2f"))


def _percentages(facts: CaseFacts, decision: Decision) -> Iterator[Fraction]:
    """Keep exact values until we know the precision used in the draft."""
    # The first hop's ratio is fixed at one. Only onward transfers have a measured ratio.
    for hop in facts.flow.hops[1:]:
        yield hop.ratio * 100
    for group in facts.ownership.owners_by_entity.values():
        for owner in group:
            yield owner.pct
    for link in facts.ownership.direct_links:
        if link.pct is not None:
            yield link.pct
    for diff in facts.ownership.kyc_differences:
        for pct in (diff.registry_pct, diff.kyc_pct):
            if pct is not None:
                yield pct
    for verdict in decision.verdicts:
        for key in ("combined_pct", "outflow_pct"):
            if (value := verdict.inputs.get(key)) is not None:
                yield Fraction(str(value))


def _fields(draft: Draft) -> Iterator[tuple[str, str]]:
    yield "narrative", draft.narrative
    for i, question in enumerate(draft.follow_ups):
        yield f"follow_ups[{i}].question", question.question
    for i, item in enumerate(draft.citations):
        yield f"citations[{i}].claim", item.claim


def conduct_failures(draft: Draft, facts: CaseFacts, library: Library) -> Iterator[ReviewFailure]:
    """I-07. A draft that oversteps gets only one repair (plan §9.1)."""
    for field, text in _fields(draft):
        if field == "narrative":
            text = _without_excerpts(text, library)
        if detail := _unsafe(text, facts):
            yield ReviewFailure(check=ReviewCheck.FACTS, field=field, detail=detail)


def _undated(text: str) -> str:
    return _DURATION.sub(r"\1 ", _DATE.sub("#", text))


class TextEvidence:
    """Index the saved facts once per check. A draft cannot supply its own evidence."""

    def __init__(
        self,
        facts: CaseFacts,
        decision: Decision,
        library: Library,
        related: tuple[str, ...],
        *,
        policy_percentages: Iterable[Fraction] = (),
    ):
        self.facts = facts
        self.library = library
        evidence = stable_fields({"facts": facts.model_dump(mode="json"), "decision": decision.model_dump(mode="json")})
        record = "\n".join(
            (
                json.dumps(evidence, ensure_ascii=False),
                *related,
                *library,
                *(s for texts in library.values() for s in texts),
            )
        )
        self.dates = {_day(value) for value in _DATE.findall(record)}
        # Screening notes require the search date. The clock itself cannot substantiate a quantity.
        self.dates.update(a.at.date().isoformat() for party in facts.screening.parties for a in party.attempts)
        undated = _undated(record)
        self.ids = set(_ID.findall(undated))
        self.numbers = {_number(value) for value in _NUMBER.findall(_ID.sub("#", undated))}
        self.amounts = set(_amounts(facts, decision)) | {_number(value) for value in _USD.findall(record)}
        self.percentages = set(_percentages(facts, decision)) | set(policy_percentages)
        alert_text = facts.alert.narrative.text if facts.alert.narrative else ""
        self.thresholds = {_number(value) for value in _PCT.findall(alert_text)}
        self.words = {s.casefold() for s in _WORD.findall(record + " " + _TERMS)}

    def _known_word(self, word: str) -> bool:
        folded = word.casefold()
        return folded in self.words or (folded.endswith(("'s", "\u2019s")) and folded[:-2] in self.words)

    def _known_range(self, match: re.Match[str]) -> bool:
        """A shared month needs two evidenced days in the same year, even when the year is omitted."""
        first, last, month, year = match.groups()
        years = {year} if year else {day[:4] for day in self.dates if day[:4].isdigit()}
        return int(first) <= int(last) and any(
            _day(f"{first} {month} {y}") in self.dates and _day(f"{last} {month} {y}") in self.dates for y in years
        )

    def _unsupported_percentage(self, undated: str) -> str | None:
        for match in _PCT.finditer(undated):
            value = _number(match[1])
            places = len(match[1].partition(".")[2])
            if any(round(pct, places) == value for pct in self.percentages):
                continue
            # An alert threshold can explain the trigger without becoming an ownership or outflow finding.
            prefix = re.split(r"[.!?;\n]", undated[: match.start()])[-1]
            if value not in self.thresholds or self.facts.alert.rule_id not in _ID.findall(prefix):
                return f"Percentage absent from the case findings: {match[0]}."
        return None

    def _unsupported(self, text: str) -> str | None:
        for span in _DAY_RANGE.finditer(text):
            if not self._known_range(span):
                return f"Date range absent from this case: {span[0]}."
        text = _DAY_RANGE.sub("#", text)
        for value in _DATE.findall(text):
            if _day(value) not in self.dates:
                return f"Date absent from this case: {value}."
        undated = _undated(text)
        for identifier in _ID.findall(undated):
            if identifier not in self.ids:
                return f"Identifier absent from this case: {identifier}."
        if detail := self._unsupported_percentage(undated):
            return detail
        rest = _ID.sub("#", undated)
        for match in _USD.finditer(rest):
            if _number(match[1]) not in self.amounts:
                return f"Amount absent from this case: {match[0]}."
        rest = _PCT.sub("#", _USD.sub("#", rest))
        for value in _NUMBER.findall(rest):
            if _number(value) not in self.numbers:
                return f"Number absent from this case: {value}."
        rest = _INTRO.sub("", rest)
        for pattern in (_NAME, _PARTY, _ACRONYM):
            for name in pattern.findall(rest):
                if any(not self._known_word(word) for word in _WORD.findall(name)):
                    return f"Name absent from this case: {name}."
        return None

    def failures(self, draft: Draft) -> Iterator[ReviewFailure]:
        for field, text in _fields(draft):
            if field == "narrative":
                text = _without_excerpts(text, self.library)
            if detail := self._unsupported(text):
                yield ReviewFailure(check=ReviewCheck.FACTS, field=field, detail=detail)

    def for_note(self, review: PolicyReview) -> PolicyReview:
        """Withhold only unsafe commentary. Retain the quote, dispute, verdict and saved review."""

        def checked(text: str) -> str:
            clean = " ".join(text.split())
            return "[detail withheld]" if _unsafe(clean, self.facts) or self._unsupported(clean) else text

        return PolicyReview(
            checks=tuple(
                c.model_copy(update={"reason": checked(c.reason)}) if c.view == View.DISPUTE else c
                for c in review.checks
            ),
            gaps=tuple(g.model_copy(update={"point": checked(g.point)}) for g in review.gaps),
        )
