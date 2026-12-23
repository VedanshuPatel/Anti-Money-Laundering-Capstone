"""Group S: screening. The answers need no model."""

from evals.fixtures.book import SCREENING_POLICY, Book

SCREENING_TEXT = [[SCREENING_POLICY]]


def add_parties(book: Book) -> None:
    _failing_service(book)
    _listed_interest(book)
    _listed_person_on_the_path(book)


def _failing_service(book: Book) -> None:
    """S-01: the search of the payee fails twice, or always."""
    for letter, customer_name, owner, payee_name, payee_owner, failures in (
        ("a", "Kestrelgate Foundry Inc", "Ignatius Moorcroft", "Thornbury Ceramics", "Jacinta Wolverton", 2),
        ("b", "Lanternhill Fasteners Inc", "Kerensa Oakeshott", "Millrace Enamels", "Lucian Farthingale", "always"),
    ):
        customer, _ = book.customer(customer_name, owner)
        person = book.person(payee_owner)
        payee = book.company(f"{payee_name} Ltd", [(person, 100)], [person])
        book.world.fault(f"{payee_name} Ltd", failures=failures)
        account, answered = book.inside(customer), failures != "always"
        book.add(
            f"S-01{letter}",
            "The third search of the payee answers" if answered else "No search of the payee ever answers",
            basis="POL-SCREEN-2026 section 6: three attempts in total, then screening_unavailable",
            settings=("max_attempts",),
            customer=customer,
            account=account,
            debit=book.pay(account, book.outside(payee)),
            path=[customer, payee],
            owners=[person],
            reasons=[] if answered else ["screening_unavailable"],
            screening="clear" if answered else "unavailable",
            evidence=[] if answered else SCREENING_TEXT,
        )


def _listed(book: Book, name: str, born: str) -> str:
    """A person whose name, date of birth and nationality agree with a list entry."""
    book.world.list_entry(name, date_of_birth=born, nationality="Arvenia", listed_on="2025-11-04")
    return book.person(name, born=born, nationality="Arvenia")


def _listed_interest(book: Book) -> None:
    """S-07: what listed people hold of the payee together."""
    customer, _ = book.customer("Marlowe Bindery Inc", "Mirabel Stonehouse")
    first, second = _listed(book, "Radomir Velinsky", "1969-03-14"), _listed(book, "Oksana Dragomirov", "1974-09-02")
    rest, director = book.person("Nathaniel Greaves"), book.person("Ottoline Fairbrother")
    payee = book.company("Quicksilver Paper Ltd", [(first, 30), (second, 20), (rest, 50)], [director])
    account = book.inside(customer)
    book.add(
        "S-07a",
        "Two listed people hold 50 percent together",
        basis="POL-SCREEN-2026 section 5: 50 percent or more in aggregate is sanctions_exposure",
        settings=("sanctions_exposure_min_pct",),
        customer=customer,
        account=account,
        debit=book.pay(account, book.outside(payee)),
        path=[customer, payee],
        owners=[first, rest],
        reasons=["sanctions_exposure"],
        screening="confirmed_match",
        evidence=SCREENING_TEXT,
    )
    customer, _ = book.customer("Nettlebank Cordage Inc", "Percival Langstaff")
    first, second = _listed(book, "Bogdan Ilyushkin", "1958-12-21"), _listed(book, "Zoya Marchenkova", "1981-06-17")
    rest, director = book.person("Quilla Henderson-Vane"), book.person("Rafferty Blackadder")
    payee = book.company("Sundial Rigging Ltd", [(first, 30), (second, 19.9), (rest, 50.1)], [director])
    account = book.inside(customer)
    book.add(
        "S-07b",
        "Two listed people hold 49.9 percent together",
        basis="POL-SCREEN-2026 section 5: below 50 percent is listed_party_interest",
        settings=("sanctions_exposure_min_pct",),
        customer=customer,
        account=account,
        debit=book.pay(account, book.outside(payee)),
        path=[customer, payee],
        owners=[first, rest],
        reasons=["listed_party_interest"],
        screening="confirmed_match",
        evidence=SCREENING_TEXT,
    )
    customer, _ = book.customer("Orchardleigh Scales Inc", "Seraphina Whitlock")
    director, owner = _listed(book, "Yevgeni Kostromin", "1963-01-30"), book.person("Tarquin Abernathy")
    payee = book.company("Harbinger Weights Ltd", [(owner, 100)], [director])
    account = book.inside(customer)
    book.add(
        "S-07c",
        "A listed person directs the payee and owns nothing",
        basis="POL-SCREEN-2026 section 5: a listed director with no majority interest is listed_party_interest",
        customer=customer,
        account=account,
        debit=book.pay(account, book.outside(payee)),
        path=[customer, payee],
        owners=[owner],
        reasons=["listed_party_interest"],
        screening="confirmed_match",
        evidence=SCREENING_TEXT,
    )


def _listed_person_on_the_path(book: Book) -> None:
    """S-13: the payee is a listed person."""
    customer, _ = book.customer("Pinecroft Harness Inc", "Ursula Vanterpool")
    payee = _listed(book, "Vsevolod Tarasenko", "1977-04-08")
    account = book.inside(customer)
    book.add(
        "S-13",
        "The payee is a listed person",
        basis="POL-SCREEN-2026 section 5: a confirmed match on a flow-path entity is sanctions_exposure",
        customer=customer,
        account=account,
        debit=book.pay(account, book.outside(payee)),
        path=[customer, payee],
        owners=[],
        reasons=["sanctions_exposure"],
        screening="confirmed_match",
        evidence=SCREENING_TEXT,
    )
