"""Group O: who owns the last holder, and who is related to the customer. The answers need no model."""

from evals.fixtures.book import EARLIER, OWNER, Book


def add_relations(book: Book) -> None:
    _shares(book)
    _each_kind_of_link(book)
    _own_owner(book)
    _disclosed_at_the_end(book)


def _shares(book: Book) -> None:
    """O-03 and O-04: 25 percent makes a beneficial owner."""
    people = [book.person() for _ in range(5)]
    others = [book.person() for _ in range(3)]
    for fixture_id, title, owners, expected in (
        ("O-03", "Five people own 20 percent each", [(person, 20) for person in people], []),
        (
            "O-04",
            "Three people own 24.99, 25 and 50.01 percent",
            [(others[0], 24.99), (others[1], 25), (others[2], 50.01)],
            others[1:],
        ),
    ):
        customer, _ = book.customer()
        payee = book.company(f"{book.company_name()} Ltd", owners, [owners[0][0]])
        account = book.inside(customer)
        book.add(
            fixture_id,
            title,
            basis="POL-SCREEN-2026 section 2: 25 percent or more, with no rounding",
            settings=("beneficial_owner_min_pct",),
            customer=customer,
            account=account,
            debit=book.pay(account, book.outside(payee)),
            path=[customer, payee],
            owners=expected,
        )


def _each_kind_of_link(book: Book) -> None:
    """O-06: one link to the customer is enough, and the KYC profile does not name the payee."""
    basis = "POL-ALERT-2026 section 3: "

    def add(letter: str, title: str, customer: str, payee: str, owners: list[str], rule: str) -> None:
        account = book.inside(customer)
        book.add(
            f"O-06{letter}",
            title,
            basis=rule,
            settings=("related_owner_min_pct",),
            customer=customer,
            account=account,
            debit=book.pay(account, book.outside(payee)),
            path=[customer, payee],
            owners=owners,
            reasons=["undisclosed_related_party"],
        )

    customer, owner = book.customer()
    other = book.person()
    payee = book.company(f"{book.company_name()} Ltd", [(other, 100)], [owner])
    add("a", "The customer's director also directs the payee", customer, payee, [other], basis + "a shared director")

    customer, owner = book.customer()
    other = book.person()
    payee = book.company(f"{book.company_name()} Ltd", [(owner, 25), (other, 75)], [other])
    add(
        "b",
        "The customer's owner holds 25 percent of the payee",
        customer,
        payee,
        [owner, other],
        basis + "25 percent of both",
    )

    customer, owner = book.customer()
    other = book.person()
    holding = book.company(f"{book.company_name()} Holdings Ltd", [(owner, 50), (other, 50)], [other])
    payee = book.company(f"{book.company_name()} Ltd", [(holding, 60), (other, 40)], [other])
    add(
        "c",
        "The customer's owner holds 30 percent of the payee through another company",
        customer,
        payee,
        [owner, other],
        basis + "25 percent effective ownership of both",
    )

    customer, _ = book.customer(address="48 Millpond Lane, Denver")
    payee, owner = book.trader(address="48 Millpond Lane, Denver")
    add("d", "The customer and the payee have one address", customer, payee, [owner], basis + "they share an address")

    customer, _ = book.customer(address="17 Tannery Row, Denver")
    payee, owner = book.trader(address="17  TANNERY ROW Denver")
    add(
        "e",
        "One address, written in two ways",
        customer,
        payee,
        [owner],
        "OP-18: spaces and capitals do not count",
    )


def _own_owner(book: Book) -> None:
    """O-07: the money goes to the customer's own owner, whom the KYC profile names as an owner."""
    cases: list[tuple[str, str, tuple[str, ...], bool, bool, str]] = [
        ("a", "The customer pays its own owner", (), False, True, "Client answer Q7: naming an owner is no disclosure"),
        ("b", "The same, but named as a related party", (OWNER,), False, False, "POL-ALERT-2026 section 3"),
        ("c", "The same as a, under the 2025 edition", (), True, False, "Client answer Q7: naming an owner is enough"),
    ]
    for letter, title, related, earlier, escalates, basis in cases:
        customer, owner = book.customer(related=related)
        account = book.inside(customer)
        book.add(
            f"O-07{letter}",
            title,
            basis=basis,
            customer=customer,
            account=account,
            debit=book.pay(account, book.outside(owner), day=EARLIER if earlier else 0),
            path=[customer, owner],
            owners=[],
            reasons=["undisclosed_related_party"] if escalates else [],
            earlier=earlier,
        )


def _disclosed_at_the_end(book: Book) -> None:
    """O-08: the money ends with a related party that the KYC profile names."""
    address = "5 Lighthouse Steps, Denver"
    last, last_owner = book.trader(address=address)
    middle, _ = book.trader()
    customer, _ = book.customer(related=(last,), address=address)
    account, held = book.inside(customer), book.inside(middle)
    debit = book.pay(account, held)
    book.pay(held, book.outside(last), 93_000, day=2)
    book.add(
        "O-08",
        "The money passes one company and ends with a disclosed related party",
        basis="POL-ALERT-2026 section 5: round_tripping counts a related party, disclosed or not",
        settings=("round_trip_min_holders",),
        customer=customer,
        account=account,
        debit=debit,
        path=[customer, middle, last],
        owners=[last_owner],
        reasons=["round_tripping"],
    )
