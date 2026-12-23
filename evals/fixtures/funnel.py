"""Group U: many people pay in, and the money leaves at once (POL-ALERT-2026 section 5, funnel_activity).

Code counts the payments. Where all counts hold, a real model compares them with the activity the bank expects.
"""

from collections.abc import Sequence

from evals.fixtures.book import USUAL, Book

EIGHT = (-13, -12, -10, -9, -7, -6, -4, -3)
"""The days of eight payments. The last is ten days after the first, and the money leaves three days after that."""
EACH = 10_000
COUNTS = "POL-ALERT-2026 section 5: eight or more credits from six or more unrelated individuals within ten days"
OUTFLOW = "Client answer Q12: 80 percent of what the individuals paid, within three days of the last credit"
SETTINGS = ("funnel_min_credits", "funnel_min_senders", "funnel_span_days")
OUTFLOW_SETTINGS = ("funnel_outflow_min_pct", "funnel_outflow_days")


def add_funnel(book: Book) -> None:
    _add(book, "U-01a", "Eight payments from six people in ten days", COUNTS, needs_model=True)
    _add(book, "U-01b", "Seven payments from six people", COUNTS, days=EIGHT[1:], fires=False)
    _add(book, "U-01c", "Eight payments from five people", COUNTS, people=5, fires=False)
    _add(book, "U-02", "One of the six people directs the customer", COUNTS, people=5, director=True, fires=False)
    _add(book, "U-03a", "79 percent of the money leaves", OUTFLOW, out=0.79, fires=False, settings=OUTFLOW_SETTINGS)
    earlier = [day - 1 for day in EIGHT]
    late = "The money leaves four days after the last payment"
    _add(book, "U-03b", late, OUTFLOW, days=earlier, fires=False, settings=OUTFLOW_SETTINGS)
    receipts = "The account also has a large business receipt in the same days"
    _add(book, "U-03c", receipts, OUTFLOW, business=True, needs_model=True, settings=OUTFLOW_SETTINGS)
    lessons = "Teaches music to private pupils. Dozens of families pay by transfer every month, a few each day."
    fits = "POL-ALERT-2026 section 5: the activity must be inconsistent with the KYC profile"
    title = "The customer teaches private pupils, so many small payments are normal"
    _add(book, "U-04a", title, fits, expected=lessons, fires=False, needs_model=True)
    vague = "OP-30: a profile too vague to compare does not explain the payments"
    title = "The KYC profile says almost nothing"
    _add(book, "U-04b", title, vague, expected="Ordinary business activity.", needs_model=True)
    _add(book, "U-05", "The payments come from six companies", COUNTS, companies=True, fires=False)
    every = "POL-ALERT-2026 section 5: record every reason that applies"
    _add(book, "U-06", "The money goes on to a listed person", every, listed=True, needs_model=True)


def _add(
    book: Book,
    fixture_id: str,
    title: str,
    basis: str,
    *,
    days: Sequence[int] = EIGHT,
    people: int = 6,
    out: float = 0.8,
    expected: str = USUAL,
    settings: tuple[str, ...] = SETTINGS,
    director: bool = False,
    companies: bool = False,
    business: bool = False,
    listed: bool = False,
    fires: bool = True,
    needs_model: bool = False,
) -> None:
    customer, owner = book.customer(expected=expected)
    account = book.inside(customer)
    senders = [book.trader()[0] if companies else book.person() for _ in range(people)]
    sources = [book.outside(sender) for sender in (*senders, *([owner] if director else []))]
    for number, day in enumerate(days):
        book.pay(sources[number % len(sources)], account, EACH, day=day, reference="Transfer")
    if business:
        book.pay(book.outside(book.trader()[0]), account, 5 * EACH, day=-8, reference="Contract payment")
    if listed:
        name, born, nationality = "Zdenka Horvatinec", "1972-03-09", "Arvenia"
        book.world.list_entry(name, date_of_birth=born, nationality=nationality)
        payee = book.person(name, born=born, nationality=nationality)
        payee_owners = []
    else:
        payee, payee_owner = book.trader()
        payee_owners = [payee_owner]
    reasons = (["funnel_activity"] if fires else []) + (["sanctions_exposure"] if listed else [])
    book.add(
        fixture_id,
        title,
        basis=basis,
        settings=settings,
        customer=customer,
        account=account,
        debit=book.pay(account, book.outside(payee), round(len(days) * EACH * out)),
        path=[customer, payee],
        owners=payee_owners,
        reasons=reasons,
        screening="confirmed_match" if listed else "clear",
        evidence=[["POL-SCREEN-2026"]] if listed else [],
        needs_model=needs_model,
    )
