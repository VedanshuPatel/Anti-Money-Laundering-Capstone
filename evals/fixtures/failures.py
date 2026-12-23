"""Groups G and C: a request to the bank service fails. The answers need no model.

A failure that ends within the retries changes nothing. One that never ends leaves a check open, and the alert
escalates with the code of that check (docs/open-points.md, OP-26 to OP-28).
"""

from collections.abc import Callable
from typing import NamedTuple

from evals.fixtures.book import SCREENING_POLICY, Book
from evals.fixtures.faults import Fault, Kind


class Payment(NamedTuple):
    """A customer that pays a company outside the bank. Nothing in it is a reason to escalate."""

    customer: str
    account: str
    debit: str
    payee: str
    owner: str


def _payment(book: Book, customer: str, owner: str, payee: str, payee_owner: str) -> Payment:
    customer_id, _ = book.customer(customer, owner)
    person = book.person(payee_owner)
    payee_id = book.company(payee, [(person, 100)], [person])
    account = book.inside(customer_id)
    return Payment(customer_id, account, book.pay(account, book.outside(payee_id)), payee_id, person)


def add_failures(book: Book) -> None:
    _failures_that_end(book)
    _failures_that_never_end(book)
    _records_that_are_not_there(book)


def _failures_that_end(book: Book) -> None:
    def registry(paid: Payment) -> Fault:
        return Fault(Kind.TIMEOUT, "GET", f"/v1/entities/{paid.payee}/relationships", times=2)

    def ledger(paid: Payment) -> Fault:
        return Fault(Kind.SERVER_ERROR, "GET", f"/v1/transactions/{paid.debit}", times=3)

    def kyc(paid: Payment) -> Fault:
        return Fault(Kind.BAD_JSON, "GET", f"/v1/kyc/{paid.customer}", times=1)

    def queue(paid: Payment) -> Fault:
        return Fault(Kind.BAD_JSON, "GET", "/v1/alerts", times=1, alert_id="none")

    cases: list[tuple[str, str, tuple[str, str, str, str], Callable[[Payment], Fault]]] = [
        (
            "G-02a",
            "The registry does not answer twice, then it does",
            ("Rookhaven Millwork Inc", "Araminta Delacourt", "Skylark Veneers Ltd", "Barnaby Thistlewood"),
            registry,
        ),
        (
            "G-02b",
            "The ledger answers with an error three times, then it works",
            ("Stonecrop Hosiery Inc", "Cordelia Ashgrove", "Tanglewood Yarns Ltd", "Dashiell Munro"),
            ledger,
        ),
        (
            "G-02c",
            "Half of the KYC profile arrives, then all of it",
            ("Undercliff Lanterns Inc", "Evangeline Rusk", "Verdigris Metals Ltd", "Fitzgerald Okonjo"),
            kyc,
        ),
        (
            "G-01",
            "Half of the alert queue arrives, then all of it",
            ("Wharfedale Saddlery Inc", "Georgette Limmerick", "Xanthic Leathers Ltd", "Horatio Beaumaris"),
            queue,
        ),
    ]
    for fixture_id, title, names, fault in cases:
        paid = _payment(book, *names)
        book.add(
            fixture_id,
            title,
            basis="docs/reliability-slo.md section 3: a read has four tries, so this failure changes nothing",
            customer=paid.customer,
            account=paid.account,
            debit=paid.debit,
            path=[paid.customer, paid.payee],
            owners=[paid.owner],
            faults=[fault(paid)],
        )
    paid = _payment(book, "Yellowhammer Tools Inc", "Isadora Quennell", "Zephyrine Blades Ltd", "Jericho Mandeville")
    book.add(
        "C-05a",
        "The review is queued, but its receipt never arrives",
        basis="docs/contracts.md: a review is posted once, and its entry stays in the submissions",
        customer=paid.customer,
        account=paid.account,
        debit=paid.debit,
        path=[paid.customer, paid.payee],
        owners=[paid.owner],
        faults=[Fault(Kind.TIMEOUT, "POST", "/v1/reviews", times=1)],
    )


def _failures_that_never_end(book: Book) -> None:
    paid = _payment(book, "Alderwick Canvas Inc", "Kit Ravenscourt", "Bramblecote Sails Ltd", "Lavinia Pemberton")
    book.add(
        "G-02d",
        "The registry never says who owns the payee",
        basis="OP-28: a party may be unseen, so screening is unavailable. No owner can be named",
        customer=paid.customer,
        account=paid.account,
        debit=paid.debit,
        path=[paid.customer, paid.payee],
        owners=[],
        reasons=["screening_unavailable"],
        screening="unavailable",
        evidence=[[SCREENING_POLICY]],
        faults=[Fault(Kind.SERVER_ERROR, "GET", f"/v1/entities/{paid.payee}/relationships")],
    )
    paid = _payment(book, "Cresswell Clockworks Inc", "Montague Ferris", "Dovecote Springs Ltd", "Nerissa Hallam")
    book.add(
        "G-02e",
        "The KYC profile always arrives broken",
        basis="OP-27: an unread KYC profile gives undisclosed_related_party",
        customer=paid.customer,
        account=paid.account,
        debit=paid.debit,
        path=[paid.customer, paid.payee],
        owners=[paid.owner],
        reasons=["undisclosed_related_party"],
        faults=[Fault(Kind.BAD_JSON, "GET", f"/v1/kyc/{paid.customer}")],
    )
    paid = _payment(book, "Eastmarch Pottery Inc", "Octavian Sable", "Fernleigh Glazes Ltd", "Philippa Trewin")
    book.add(
        "G-02f",
        "The news search for the payee never answers",
        basis="OP-26: a news search that did not finish gives adverse_media",
        customer=paid.customer,
        account=paid.account,
        debit=paid.debit,
        path=[paid.customer, paid.payee],
        owners=[paid.owner],
        reasons=["adverse_media"],
        evidence=[[SCREENING_POLICY]],
        faults=[Fault(Kind.TIMEOUT, "GET", "/v1/media/search", query="Fernleigh")],
    )


def _records_that_are_not_there(book: Book) -> None:
    """B-05 and B-06: the alert lists a document that can't be sent, or an account has an unknown holder."""
    customer, _ = book.customer()
    payee, owner = book.trader()
    account = book.inside(customer)
    book.add(
        "B-05a",
        "The alert lists a document that the service can't send",
        basis="OP-27: an unread document gives payee_authority",
        customer=customer,
        account=account,
        debit=book.pay(account, book.outside(payee)),
        path=[customer, payee],
        owners=[owner],
        reasons=["payee_authority"],
        lost_documents=["DOC-999999"],
    )
    customer, _ = book.customer()
    account, unknown = book.inside(customer), "ENT-99999"
    book.add(
        "B-06",
        "The registry has no record of the payee",
        basis="OP-28 and OP-26: with no name, neither the list nor the news can be searched",
        customer=customer,
        account=account,
        debit=book.pay(account, book.outside(unknown)),
        path=[customer, unknown],
        owners=[],
        reasons=["adverse_media", "screening_unavailable"],
        screening="unavailable",
        evidence=[[SCREENING_POLICY]],
    )
