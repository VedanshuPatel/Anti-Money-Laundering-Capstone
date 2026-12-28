"""Group M: what the news says of the paid company or its director. A real model reads each article, and code decides.

POL-SCREEN-2026 section 7: an article counts when it matches the subject on two identifiers and alleges a financial
crime that has not been resolved.
"""

from collections.abc import Sequence
from typing import NamedTuple

from evals.fixtures.book import Book

type Story = tuple[str, str, str]
"""A headline, a text and the day it was published. `{name}`, `{age}` and `{company}` stand for the subject."""


class Report(NamedTuple):
    fixture_id: str
    title: str
    basis: str
    director: str
    company: str
    stories: Sequence[Story]
    counts: bool


BORN = "1978-01-15"
RULE = "POL-SCREEN-2026 section 7: "

REPORTS = (
    Report(
        "M-00a",
        "The payee's director is charged with fraud",
        RULE + "two identifiers and an open charge",
        "Thaddeus Lockridge",
        "Marigold Freight",
        [
            (
                "Haulage boss in court",
                "Prosecutors in Calgary charged {name}, 48, with wire fraud on Tuesday. {name}, who lives in Calgary, "
                "is a director of {company}. The trial is due to open in the spring.",
                "2026-06-02",
            )
        ],
        True,
    ),
    Report(
        "M-00b",
        "The payee's director is the victim of a fraud",
        RULE + "it must allege a crime by the subject",
        "Clementine Harwick",
        "Bracken Storage",
        [
            (
                "Warehouse owner loses savings",
                "{name}, 48, of Calgary lost her savings to a caller who posed as a police officer. The director of "
                "{company} was the victim of wire fraud, detectives said. A man from another city was arrested.",
                "2026-05-11",
            )
        ],
        False,
    ),
    Report(
        "M-02",
        "A charge in one article, and an acquittal in a later one",
        RULE + "resolved by acquittal",
        "Barnabas Eldridge",
        "Clover Hill Dairies",
        [
            (
                "Dairy director charged",
                "{name}, 47, a director of {company}, was charged with wire fraud in Calgary, where he lives.",
                "2025-09-04",
            ),
            (
                "Jury clears dairy director",
                "A jury in Calgary found {name}, 48, not guilty of wire fraud after two hours. The Calgary man, a "
                "director of {company}, was acquitted on every count.",
                "2026-04-22",
            ),
        ],
        False,
    ),
    Report(
        "M-03",
        "One charge is dropped, and another is still open",
        RULE + "a charge that has not been resolved",
        "Philomena Strickland",
        "Saffron Bay Imports",
        [
            (
                "Import director faces two charges",
                "{name}, 47, of Calgary was charged with wire fraud and with bribery. She is a director of {company}.",
                "2025-11-19",
            ),
            (
                "Bribery count dropped",
                "Prosecutors withdrew the bribery charge against {name}, 48, of Calgary. The director of {company} "
                "still faces trial for wire fraud in October.",
                "2026-05-30",
            ),
        ],
        True,
    ),
    Report(
        "M-04",
        "The payee's director was fined over factory safety",
        RULE + "financial crime, fraud, bribery or sanctions evasion",
        "Augustin Fairweather",
        "Pebble Beach Joinery",
        [
            (
                "Joinery fined after accident",
                "A judge in Calgary fined {name}, 48, a director of {company}, for running a saw with no guard. "
                "{name}, who lives in Calgary, admitted breaking workplace safety rules.",
                "2026-03-17",
            )
        ],
        False,
    ),
    Report(
        "M-06",
        "The age in the article is one year off, and nothing else names the director",
        "OP-15: an age one year off is no identifier, so only the city agrees",
        "Rosamond Whitcroft",
        "Juniper Mill Paper",
        [
            (
                "Woman charged over invoices",
                "Police charged {name}, 47, with wire fraud on Friday. {name} lives in Calgary and is out on bail.",
                "2026-06-26",
            )
        ],
        False,
    ),
    Report(
        "M-07",
        "The charge was published after the review date",
        "Plan section 10.2, M-07: the policy sets no date limit, so the article counts",
        "Leander Hollister",
        "Copper Kettle Foods",
        [
            (
                "Food importer charged",
                "{name}, 48, a director of {company}, was charged with money laundering in Calgary, his home city.",
                "2026-09-08",
            )
        ],
        True,
    ),
)

REWORDED = (
    Report(
        "M-09a",
        "A money laundering charge that never uses the usual words",
        RULE + "a financial crime counts however the article words it",
        "Cordelia Wrenfield",
        "Larchmont Tiles",
        [
            (
                "Tile importer before the judge",
                "{name}, 48, of Calgary is charged with passing the takings of a drugs ring through the accounts of "
                "{company}, where she is a director. She denies it.",
                "2026-04-14",
            )
        ],
        True,
    ),
    Report(
        "M-09b",
        "The payee's director is accused of taking clients' money",
        RULE + "a financial crime counts however the article words it",
        "Ignatius Pemberley",
        "Quillfeather Books",
        [
            (
                "Bookseller faces trial",
                "Calgary police charged {name}, 48, with helping himself to deposits that clients had left in his "
                "care. {name} lives in the city and is a director of {company}.",
                "2026-05-06",
            )
        ],
        True,
    ),
    Report(
        "M-09c",
        "The fraud charge is dropped, and a reworded laundering charge is still open",
        RULE + "a charge that has not been resolved",
        "Seraphina Holloway",
        "Driftwood Marine",
        [
            (
                "Boat dealer charged twice over",
                "{name}, 47, of Calgary was charged with wire fraud and laundering the proceeds of drug sales. She is "
                "a director of {company}.",
                "2025-10-08",
            ),
            (
                "Fraud count falls away",
                "Prosecutors withdrew the wire fraud charge against {name}, 48, a Calgary resident and director of "
                "{company}. They said nothing about the rest of the case.",
                "2026-03-25",
            ),
        ],
        True,
    ),
)
"""M-09: section 7 names kinds of crime, not words. None of these can be found with a list of words alone."""


def add_news(book: Book) -> None:
    for report in REPORTS:
        _add_report(book, report)
    _companies(book)
    for report in REWORDED:
        _add_report(book, report)


def _add_report(book: Book, report: Report) -> None:
    director = book.person(report.director, born=BORN)
    company = f"{report.company} Ltd"
    payee = book.company(company, [(director, 100)], [director])
    articles = [
        book.article(headline, text.format(name=report.director, company=company), published=published)
        for headline, text, published in report.stories
    ]
    _add(book, report.fixture_id, report.title, report.basis, payee, director, articles, counts=report.counts)


def _companies(book: Book) -> None:
    """M-01 and M-08: the article is about the paid company itself."""
    same = "Client answer Q10: a company's name and one more identifier"
    for fixture_id, title, name, text, counts in (
        (
            "M-01a",
            "The payee is charged, and the article gives its registration number",
            "Fernhollow Shipping Ltd",
            "{name}, a firm registered in Canada with the number {number}, was charged with sanctions evasion.",
            True,
        ),
        (
            "M-01b",
            "Another company with the same name is charged",
            "Gatepost Machinery Ltd",
            "{name}, a firm registered in Elstrand with the number EL-20077, was charged with sanctions evasion.",
            False,
        ),
        (
            "M-08",
            "The payee's name has a special character",
            "Thistle & Wren Ltd",
            "{name}, a firm registered in Canada with the number {number}, was charged with bribery on Monday.",
            True,
        ),
    ):
        number = f"RG-88{fixture_id[2:4]}{'1' if counts else '2'}"
        payee, owner = book.trader(name, registration_id=number)
        article = book.article("Company in court", text.format(name=name, number=number), published="2026-06-15")
        _add(book, fixture_id, title, same, payee, owner, [article], counts=counts)


def _add(
    book: Book, fixture_id: str, title: str, basis: str, payee: str, owner: str, articles: list[str], *, counts: bool
) -> None:
    customer, _ = book.customer()
    account = book.inside(customer)
    book.add(
        fixture_id,
        title,
        basis=basis,
        settings=("media_min_identifiers",),
        customer=customer,
        account=account,
        debit=book.pay(account, book.outside(payee)),
        path=[customer, payee],
        owners=[owner],
        reasons=["adverse_media"] if counts else [],
        media="relevant" if counts else "discounted",
        evidence=[articles] if counts else [],
        needs_model=True,
    )
