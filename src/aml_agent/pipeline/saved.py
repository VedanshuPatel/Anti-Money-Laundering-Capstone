"""The shapes of the saved steps that hold more than one agent's findings."""

from aml_agent.contracts import (
    AlertDetail,
    Article,
    Document,
    DocumentFindings,
    EditionResult,
    ScreeningFindings,
    SecondRead,
    UntrustedText,
)
from aml_agent.contracts.base import Contract


class SavedEditions(Contract):
    """The edition check, with the text of each procedure in force, so a restart fetches no policy again.

    `alert` is the alert every later step works from. A restart compares it with the one the bank then gives.
    """

    alert: AlertDetail
    result: EditionResult
    texts: tuple[UntrustedText, ...]


class SavedDocuments(Contract):
    findings: DocumentFindings
    originals: tuple[Document, ...]


class SavedScreening(Contract):
    findings: ScreeningFindings
    originals: tuple[Article, ...]


class SecondReads(Contract):
    documents: DocumentFindings
    screening: ScreeningFindings
    reads: tuple[SecondRead, ...]
