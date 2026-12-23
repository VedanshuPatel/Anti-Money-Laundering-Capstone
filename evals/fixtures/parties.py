"""Group S: screening. The answers need no model."""

from evals.fixtures.book import SCREENING_POLICY, Book

SCREENING_TEXT = [[SCREENING_POLICY]]


def add_parties(book: Book) -> None:
    _failing_service(book)
    _listed_interest(book)
    _listed_person_on_the_path(book)
    _people_who_look_listed(book)
    _companies_that_look_listed(book)
    _match_and_outage(book)
    _names_that_cannot_be_searched(book)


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


def _pay_company_of(book: Book, owner: str) -> tuple[str, str, str, str]:
    """A customer pays a company that this person owns. The customer, its account, the debit and the company."""
    customer, _ = book.customer()
    payee = book.company(f"{book.company_name()} Ltd", [(owner, 100)], [owner])
    account = book.inside(customer)
    return customer, account, book.pay(account, book.outside(payee)), payee


def _people_who_look_listed(book: Book) -> None:
    """S-02, S-03, S-04 and S-10: the owner of the payee has the name of a listed person."""
    rule = "POL-SCREEN-2026 section 3: "
    cases = [
        (
            "S-02",
            "An alias and the date of birth agree, the nationality differs",
            rule + "two identifiers agree (Q8)",
            True,
        ),
        (
            "S-03",
            "The list gives no date of birth and no nationality",
            "Client answer Q9: missing is not agreeing",
            False,
        ),
        ("S-04", "The nationality agrees and the date of birth differs", rule + "at least two must agree", False),
        ("S-10", "The registry writes the name with accents and the list without", rule + "the name agrees", True),
    ]
    people = [
        book.person("Lubomir Zdravkov", born="1966-05-23", nationality="Corvant"),
        book.person("Anastazja Wrzesniewska", born="1979-10-11", nationality="Arvenia"),
        book.person("Casimir Dobrowolny", born="1984-02-28", nationality="Arvenia"),
        book.person("Iñaki Núñez Güemes", born="1971-08-19", nationality="Arvenia"),
    ]
    aliases = ["Lubomir Zdravkov"]
    book.world.list_entry("Lyubo Krastanov", aliases=aliases, date_of_birth="1966-05-23", nationality="Arvenia")
    book.world.list_entry("Anastazja Wrzesniewska")
    book.world.list_entry("Casimir Dobrowolny", date_of_birth="1951-07-04", nationality="Arvenia")
    book.world.list_entry("Inaki Nunez Guemes", date_of_birth="1971-08-19", nationality="Arvenia")
    for (fixture_id, title, basis, confirmed), person in zip(cases, people, strict=True):
        customer, account, debit, payee = _pay_company_of(book, person)
        book.add(
            fixture_id,
            title,
            basis=basis,
            settings=("person_min_identifiers",),
            customer=customer,
            account=account,
            debit=debit,
            path=[customer, payee],
            owners=[person],
            reasons=["sanctions_exposure"] if confirmed else [],
            screening="confirmed_match" if confirmed else "possible_match_discounted",
            evidence=SCREENING_TEXT if confirmed else [],
        )


def _companies_that_look_listed(book: Book) -> None:
    """S-05 and S-06: the payee has the name of a listed company."""
    cases = [
        ("S-05", "The registration number agrees", "Obsidian Freightways", "RG-990125", "Corvant", True),
        ("S-06a", "The jurisdiction agrees and the name is the same", "Palisade Minerals", "", "Canada", True),
        ("S-06b", "Neither the number nor the jurisdiction agrees", "Rampart Chemicals", "RG-770431", "Arvenia", False),
    ]
    for fixture_id, title, name, number, jurisdiction, confirmed in cases:
        book.world.list_entry(f"{name} Ltd", kind="company", registration_id=number or None, jurisdiction=jurisdiction)
        payee, owner = book.trader(f"{name} Ltd", registration_id=number if fixture_id == "S-05" else "")
        customer, _ = book.customer()
        account = book.inside(customer)
        book.add(
            fixture_id,
            f"The payee has the name of a listed company. {title}",
            basis="POL-SCREEN-2026 section 3: a company needs its registration number or jurisdiction to agree",
            customer=customer,
            account=account,
            debit=book.pay(account, book.outside(payee)),
            path=[customer, payee],
            owners=[owner],
            reasons=["sanctions_exposure"] if confirmed else [],
            screening="confirmed_match" if confirmed else "possible_match_discounted",
            evidence=SCREENING_TEXT if confirmed else [],
        )


def _match_and_outage(book: Book) -> None:
    """S-09: one party is listed, and the search of another never answers."""
    customer, _ = book.customer()
    listed, director = _listed(book, "Miroslav Hadzhiev", "1960-11-08"), book.person("Evander Pettibone")
    payee = book.company("Cartwheel Bearings Ltd", [(listed, 100)], [director])
    book.world.fault("Evander Pettibone", failures="always")
    account = book.inside(customer)
    book.add(
        "S-09",
        "One party is listed, and the search of another never answers",
        basis="Client answer Q13: unavailable comes first, and every code that applies is listed",
        settings=("max_attempts",),
        customer=customer,
        account=account,
        debit=book.pay(account, book.outside(payee)),
        path=[customer, payee],
        owners=[listed],
        reasons=["sanctions_exposure", "screening_unavailable"],
        screening="unavailable",
        evidence=SCREENING_TEXT,
    )


def _names_that_cannot_be_searched(book: Book) -> None:
    """S-11 and S-12: the service refuses the name, or has nothing to compare."""
    unscreened = ["screening_unavailable"]
    for fixture_id, name, title, reasons in (
        ("S-11", "Дмитрий Соколов", "The payee's name is in another alphabet", unscreened),
        # The news search refuses two letters as well, so that check failed too (OP-26).
        ("S-12", "Li", "The payee's name has two letters", ["adverse_media", *unscreened]),
    ):
        customer, _ = book.customer()
        payee, account = book.person(name), book.inside(customer)
        book.add(
            fixture_id,
            title,
            basis="OP-28: a party that can't be searched gives screening_unavailable, and is never called clear",
            customer=customer,
            account=account,
            debit=book.pay(account, book.outside(payee)),
            path=[customer, payee],
            owners=[],
            reasons=reasons,
            screening="unavailable",
            evidence=SCREENING_TEXT,
        )
