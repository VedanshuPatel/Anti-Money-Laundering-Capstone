"""What the Document and profile agent finds (plan §3.1, §6.5, §6.6; docs/contracts.md section 3.4)."""

import datetime as dt
from enum import StrEnum

from aml_agent.contracts.base import Contract, ModelOutput, NonEmpty, Quoted, Source, Stated


class DocKind(StrEnum):
    INVOICE = "invoice"
    CALLBACK_RECORD = "callback_record"
    SUPPLIER_LETTER = "supplier_letter"
    CUSTOMER_EXPLANATION = "customer_explanation"
    OTHER = "other"


class RecordParty(StrEnum):
    BANK = "bank"
    SUPPLIER = "supplier"
    PAYEE = "payee"
    CUSTOMER = "customer"


class ContactSource(StrEnum):
    DETAILS_ON_FILE = "details_on_file"
    DETAILS_SUPPLIED_WITH_REQUEST = "details_supplied_with_request"


class AuthorityResult(StrEnum):
    CONFIRMED = "confirmed"
    DENIED = "denied"
    NOT_REACHED = "not_reached"
    WITHDRAWN = "withdrawn"


class StatedPurpose(StrEnum):
    SUPPLIER_INVOICE = "supplier_invoice"
    OTHER = "other"


def account_key(value: str) -> str:
    """OP-23 permits only spaces and hyphens to vary. Preserve case and leading zeros."""
    return value.replace(" ", "").replace("-", "")


class InvoiceAccount(Contract):
    """A source passage linking a particular invoice and account."""

    invoice_number: NonEmpty
    account_number: NonEmpty
    quote: NonEmpty


class DocReading(ModelOutput):
    """What a reading call takes from one document (plan §6.5). It asks who did what, never whether it was valid.

    Each `Stated` field is "unstated" when the document doesn't say it. Invoice and account numbers are the exact
    numbers the document covers. Code, not the model, decides what they support.
    """

    kind: Stated[DocKind]
    made_by: Stated[RecordParty]
    supplied_by: Stated[RecordParty]
    contact_source: Stated[ContactSource]
    result: Stated[AuthorityResult]
    confirmed_by: Stated[str]
    invoice_numbers: tuple[Quoted[str], ...]
    account_numbers: tuple[Quoted[str], ...]
    made_on: Stated[dt.date]
    valid_from: Stated[dt.date]
    valid_until: Stated[dt.date]
    stated_purpose: Stated[StatedPurpose]
    signed: Stated[bool] = Stated[bool](value=None, quote=None)
    supplier_letterhead: Stated[bool] = Stated[bool](value=None, quote=None)
    invoice_amount: Stated[str] = Stated[str](value=None, quote=None)
    invoice_currency: Stated[str] = Stated[str](value=None, quote=None)
    invoice_accounts: tuple[InvoiceAccount, ...] = ()
    confirmed_by_role: Stated[RecordParty] = Stated[RecordParty](value=None, quote=None)
    unclear_validity: Stated[str] = Stated[str](value=None, quote=None)

    def names_account(self, account: str) -> bool:
        key = account_key(account)
        return bool(key) and any(account_key(item.value) == key for item in self.account_numbers)

    def invoices_for(self, account: str) -> set[str]:
        """A single invoice and account are unambiguous. Larger lists require quoted links."""
        numbers = {item.value for item in self.invoice_numbers}
        if self.invoice_accounts:
            return {
                link.invoice_number
                for link in self.invoice_accounts
                if link.invoice_number in numbers and account_key(link.account_number) == account_key(account)
            }
        accounts = {account_key(item.value) for item in self.account_numbers}
        return numbers if len(numbers) == 1 and accounts == {account_key(account)} else set()


class DocFacts(Contract):
    """One document of the alert's manifest. `reading` is None when it couldn't be fetched or read."""

    doc_id: str
    reading: DocReading | None
    source: Source | None = None


class ActivityFit(StrEnum):
    CONSISTENT = "consistent"
    INCONSISTENT = "inconsistent"
    UNCLEAR = "unclear"


class ActivityJudgment(ModelOutput):
    """The funnel comparison: whether the activity fits the KYC expected activity, with a quote from it."""

    judgment: ActivityFit
    quote: str


class Disagreement(Contract):
    """Two reads of one source that disagree, and the fields they disagree on."""

    source_id: str
    fields: tuple[str, ...]


class DocumentFindings(Contract):
    """Every document read alone, where the credited account was found, and the funnel comparison if it ran."""

    documents: tuple[DocFacts, ...]
    account_found_in: tuple[str, ...]
    activity_judgment: ActivityJudgment | None
    disagreements: tuple[Disagreement, ...]
