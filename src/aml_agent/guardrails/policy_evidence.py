"""Check every verdict and restore source characters before a review can reach the note."""

import re
from collections.abc import Mapping

from aml_agent.contracts import Decision, ModelInvalidOutput, PolicyReview

# Keep word boundaries, case, numerical values and operators. Ignore typographic separators.
_TOKEN = re.compile(r"\d+(?:[.,]\d+)+|\w+|[-\u2212%<>=+/$€£]")


def restore_quote(quote: str, text: str, *, require_unique: bool = False) -> str | None:
    """Find the contiguous source span, preserving signs, words, digits and case."""
    words = _TOKEN.findall(quote)
    if not words:
        return None
    tokens = list(_TOKEN.finditer(text))
    restored = None
    for start, token in enumerate(tokens):
        if token[0] != words[0]:
            continue
        candidate = tokens[start : start + len(words)]
        if [part[0] for part in candidate] != words:
            continue
        if restored is not None:
            return None
        left, right = token.start(), candidate[-1].end()
        if quote[-1] in ".!?;:" and right < len(text) and text[right] in ".!?;:":
            right += 1
        if quote[0] in "\"'“\u2018" and left and text[left - 1] in "\"'“\u2018":
            left -= 1
        if quote[-1] in "\"'”\u2019" and right < len(text) and text[right] in "\"'”\u2019":
            right += 1
        restored = text[left:right]
        if not require_unique:
            break
    return restored


def policy_quote(quote: str, policies: Mapping[str, str]) -> str:
    """Only a contiguous slice of one effective source may be used."""
    quote = quote.strip()
    if len(quote) >= 15:
        if any(quote in text for text in policies.values()):
            return quote
        for text in policies.values():
            restored = restore_quote(quote, text)
            if restored and len(restored) >= 15:
                return restored
    raise ModelInvalidOutput("Policy quote missing or too short")


NOT_REVIEWED = PolicyReview(checks=(), gaps=())
"""Stands for a policy review that failed after its retries. The engine's verdicts stand without it (OP-42)."""


def review_for_note(review: PolicyReview, decision: Decision, policies: Mapping[str, str]) -> PolicyReview:
    """The review a draft is written and judged with: a checked one, or `NOT_REVIEWED` as it is."""
    return review if review == NOT_REVIEWED else check_review(review, decision, policies)


def check_review(review: PolicyReview, decision: Decision, policies: Mapping[str, str]) -> PolicyReview:
    codes = [v.code for v in decision.verdicts]
    if sorted(c.code for c in review.checks) != sorted(codes):
        raise ModelInvalidOutput("Expected one policy check per verdict")
    if any(g.code is not None and g.code not in codes for g in review.gaps):
        raise ModelInvalidOutput("Unknown policy gap code")
    if any(not c.reason.strip() for c in review.checks) or any(not g.point.strip() for g in review.gaps):
        raise ModelInvalidOutput("Missing policy explanation")
    return PolicyReview(
        checks=tuple(c.model_copy(update={"quote": policy_quote(c.quote, policies)}) for c in review.checks),
        gaps=tuple(g.model_copy(update={"quote": policy_quote(g.quote, policies)}) for g in review.gaps),
    )
