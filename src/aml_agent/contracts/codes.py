"""The enumerations of docs/OUTPUT_CONTRACT.md."""

from enum import StrEnum


class ReasonCode(StrEnum):
    """The contract's eight reason codes. No other code exists (ADR 0008)."""

    PAYEE_AUTHORITY = "payee_authority"
    ROUND_TRIPPING = "round_tripping"
    UNDISCLOSED_RELATED_PARTY = "undisclosed_related_party"
    FUNNEL_ACTIVITY = "funnel_activity"
    SANCTIONS_EXPOSURE = "sanctions_exposure"
    LISTED_PARTY_INTEREST = "listed_party_interest"
    ADVERSE_MEDIA = "adverse_media"
    SCREENING_UNAVAILABLE = "screening_unavailable"


class Disposition(StrEnum):
    CLOSE = "close"
    ESCALATE = "escalate"


class ScreeningResult(StrEnum):
    CLEAR = "clear"
    POSSIBLE_MATCH_DISCOUNTED = "possible_match_discounted"
    CONFIRMED_MATCH = "confirmed_match"
    UNAVAILABLE = "unavailable"


class AdverseMedia(StrEnum):
    RELEVANT = "relevant"
    DISCOUNTED = "discounted"
    NONE = "none"
