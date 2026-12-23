"""Group T and part of O: where the money went, and who owns the last holder. The answers need no model."""

from evals.fixtures.book import AMOUNT, Book


def add_tracing(book: Book) -> None:
    _amount_limits(book)
    _back_to_the_customer(book)
    _people_on_the_path(book)
    _split_ownership(book)
    _days(book)
    _which_transfer(book)
    _no_single_transfer(book)
    _repeated_holders(book)
    _long_path(book)


def _amount_limits(book: Book) -> None:
    """T-02: 85 to 100 percent of what arrived is followed."""
    cases = [
        ("a", "Ormsby Tilework Inc", "Farrah Quillfeather", "Juniper Rail Parts", "Vostok Lumen", 84_900, False),
        ("b", "Brackwater Kilns Inc", "Tobias Wrenmoor", "Saltmarsh Bearings", "Cobalt Heron", 85_000, True),
        ("c", "Dunmere Glazing Inc", "Priya Ellacott", "Ironbark Couplings", "Yarrow Vista", 100_000, True),
        ("d", "Foxhollow Pumps Inc", "Leopold Strand", "Umber Valley Castings", "Zinnia Crest", 100_100, False),
    ]
    people = [("Hollis Brandreth", "Imani Kestrel"), ("Jorge Pallister", "Katya Lindqvist")]
    people += [("Marcus Oyelaran", "Noor Tavistock"), ("Oskar Pemberley", "Quentin Rosewarne")]
    for (letter, name, owner, first, second, amount, followed), (first_owner, second_owner) in zip(
        cases, people, strict=True
    ):
        customer, _ = book.customer(name, owner)
        first_person, second_person = book.person(first_owner), book.person(second_owner)
        middle = book.company(f"{first} Ltd", [(first_person, 100)], [first_person])
        last = book.company(f"{second} Ltd", [(second_person, 100)], [second_person])
        account, held = book.inside(customer), book.inside(middle)
        debit = book.pay(account, held)
        book.pay(held, book.outside(last), amount, day=1)
        percent = 100 * amount / AMOUNT
        book.add(
            f"T-02{letter}",
            f"The next transfer is {percent:g} percent of what arrived",
            basis="POL-ALERT-2026 section 2: 85 to 100 percent of the amount received",
            settings=("trace_min_pct", "trace_max_pct"),
            customer=customer,
            account=account,
            debit=debit,
            path=[customer, middle, last] if followed else [customer, middle],
            owners=[second_person] if followed else [first_person],
        )


def _back_to_the_customer(book: Book) -> None:
    """T-07: the money passes two others and comes back."""
    customer, owner = book.customer("Greywether Looms Inc", "Rosalind Achterberg")
    one, two = book.person("Silas Montcrieff"), book.person("Thandeka Umbridge")
    first = book.company("Peregrine Dyeworks Ltd", [(one, 100)], [one])
    second = book.company("Mistral Carding Ltd", [(two, 100)], [two])
    account, held_first, held_second = book.inside(customer), book.inside(first), book.inside(second)
    debit = book.pay(account, held_first)
    book.pay(held_first, held_second, 95_000, day=2)
    book.pay(held_second, account, 92_000, day=4)
    book.add(
        "T-07b",
        "The money passes two companies and returns to the customer",
        basis="POL-ALERT-2026 section 5, round_tripping: three or more holders, and the funds end with the customer",
        customer=customer,
        account=account,
        debit=debit,
        path=[customer, first, second, customer],
        owners=[owner],
        reasons=["round_tripping"],
    )


def _people_on_the_path(book: Book) -> None:
    """T-10: a person holds an account on the path."""
    customer, _ = book.customer("Halcyon Turnery Inc", "Ulrich Vandermeer")
    middle, owner = book.person("Wilhelmina Straker"), book.person("Xavier Dunmore")
    last = book.company("Bluestem Joinery Ltd", [(owner, 100)], [owner])
    account, held = book.inside(customer), book.inside(middle)
    debit = book.pay(account, held)
    book.pay(held, book.outside(last), 90_000, day=3)
    book.add(
        "T-10a",
        "A person stands in the middle of the path",
        basis="Client answer Q6: a person who holds an account is on the path",
        customer=customer,
        account=account,
        debit=debit,
        path=[customer, middle, last],
        owners=[owner],
    )
    customer, _ = book.customer("Inverlochy Brassworks Inc", "Yolanda Fitzwarren")
    payee = book.person("Zebediah Cormorant")
    account = book.inside(customer)
    book.add(
        "T-10b",
        "A person is the last holder",
        basis="Client answer Q6: a person has no beneficial owners, so the list is empty",
        customer=customer,
        account=account,
        debit=book.pay(account, book.outside(payee)),
        path=[customer, payee],
        owners=[],
    )


def _split_ownership(book: Book) -> None:
    """O-01: 12.5 percent through each of two chains, five levels deep. Every other owner stays below 25."""
    customer, _ = book.customer("Jasperfield Optics Inc", "Anselm Birkenshaw")
    target = book.person("Bettina Szarkowski")
    others = [
        book.person(name)
        for name in (
            "Caspian Holloway",
            "Delphine Marchetti",
            "Emeka Nightingale",
            "Freya Hollingbourne",
            "Gideon Prasad",
            "Henrike Balthazar",
        )
    ]
    chains = []
    for side, names in enumerate(
        (
            ("Tamarack", "Willowmere", "Candlewick", "Osprey"),
            ("Larchmont", "Fennimore", "Dovetail", "Kingfisher"),
        )
    ):
        fourth = book.company(f"{names[3]} Nominee Ltd", [(target, 100)], [others[side]])
        third = book.company(f"{names[2]} Assets Ltd", [(fourth, 100)], [others[side]])
        second = book.company(f"{names[1]} Interests Ltd", [(third, 50), (others[side + 4], 50)], [others[side]])
        minority = [(others[side * 2], 25), (others[side * 2 + 1], 25)]
        chains.append(book.company(f"{names[0]} Capital Ltd", [(second, 50), *minority], [others[side]]))
    payee = book.company("Nightjar Lensworks Ltd", [(chain, 50) for chain in chains], [others[0]])
    account = book.inside(customer)
    book.add(
        "O-01",
        "One person holds 12.5 percent through each of two chains",
        basis="POL-SCREEN-2026 section 2: multiply along each chain and add the chains. 12.5 and 12.5 make 25",
        settings=("beneficial_owner_min_pct",),
        customer=customer,
        account=account,
        debit=book.pay(account, book.outside(payee)),
        path=[customer, payee],
        owners=[target],
    )


def _days(book: Book) -> None:
    """T-01: a transfer within five calendar days is followed."""
    for letter, day, followed in (("a", 0, True), ("b", 5, True), ("c", 6, False)):
        customer, _ = book.customer()
        (middle, middle_owner), (last, last_owner) = book.trader(), book.trader()
        account, held = book.inside(customer), book.inside(middle)
        debit = book.pay(account, held)
        book.pay(held, book.outside(last), 95_000, day=day)
        book.add(
            f"T-01{letter}",
            f"The next transfer leaves {day} days after the money arrived",
            basis="POL-ALERT-2026 section 2: within 5 calendar days after the funds arrived. The first day counts (Q3)",
            settings=("trace_window_days",),
            customer=customer,
            account=account,
            debit=debit,
            path=[customer, middle, last] if followed else [customer, middle],
            owners=[last_owner] if followed else [middle_owner],
        )


def _which_transfer(book: Book) -> None:
    """T-03 and T-04: more than one transfer leaves the account."""
    customer, _ = book.customer()
    (middle, _), (first, first_owner), (second, _) = book.trader(), book.trader(), book.trader()
    account, held = book.inside(customer), book.inside(middle)
    debit = book.pay(account, held)
    book.pay(held, book.outside(second), 90_000, day=3)
    book.pay(held, book.outside(first), 90_000, day=1)
    book.add(
        "T-03",
        "Two transfers of the same size qualify",
        basis="Client answer Q2: the earliest is followed",
        customer=customer,
        account=account,
        debit=debit,
        path=[customer, middle, first],
        owners=[first_owner],
    )
    customer, _ = book.customer()
    (middle, _), (small, _), (large, large_owner), (regular, _) = (book.trader() for _ in range(4))
    account, held = book.inside(customer), book.inside(middle)
    debit = book.pay(account, held)
    book.pay(held, book.outside(small), 87_000, day=1)
    book.pay(held, book.outside(large), 90_000, day=2)
    book.pay(held, book.outside(regular), 140_000, day=2)
    book.add(
        "T-04",
        "Two transfers qualify, and a larger one does not",
        basis="POL-ALERT-2026 section 2: the largest that qualifies. 140 percent does not",
        settings=("trace_max_pct",),
        customer=customer,
        account=account,
        debit=debit,
        path=[customer, middle, large],
        owners=[large_owner],
    )


def _no_single_transfer(book: Book) -> None:
    """T-06: the money leaves in two halves."""
    customer, _ = book.customer()
    (middle, middle_owner), (first, _), (second, _) = book.trader(), book.trader(), book.trader()
    account, held = book.inside(customer), book.inside(middle)
    debit = book.pay(account, held)
    book.pay(held, book.outside(first), 50_000, day=1)
    book.pay(held, book.outside(second), 50_000, day=2)
    book.add(
        "T-06",
        "The money leaves in two halves",
        basis="POL-ALERT-2026 section 2: an outgoing transfer of 85 to 100 percent. No half is, so the path ends",
        settings=("trace_min_pct",),
        customer=customer,
        account=account,
        debit=debit,
        path=[customer, middle],
        owners=[middle_owner],
    )


def _repeated_holders(book: Book) -> None:
    """T-07, T-08 and T-09: a holder comes back, or has two accounts."""
    customer, owner = book.customer()
    middle, _ = book.trader()
    account, held = book.inside(customer), book.inside(middle)
    debit = book.pay(account, held)
    book.pay(held, account, 95_000, day=2)
    book.add(
        "T-07a",
        "The money passes one company and returns to the customer",
        basis="OP-10: three or more holders means three different ones, so this is not round_tripping",
        settings=("round_trip_min_holders",),
        customer=customer,
        account=account,
        debit=debit,
        path=[customer, middle, customer],
        owners=[owner],
    )
    customer, _ = book.customer()
    (first, first_owner), (second, _) = book.trader(), book.trader()
    account, held_first, held_second = book.inside(customer), book.inside(first), book.inside(second)
    debit = book.pay(account, held_first)
    book.pay(held_first, held_second, 97_000, day=1)
    book.pay(held_second, held_first, 94_000, day=2)
    book.add(
        "T-08",
        "The money goes back and forth between two companies",
        basis="Client answer Q4: tracing stops at the repeated account, and its holder is listed again",
        customer=customer,
        account=account,
        debit=debit,
        path=[customer, first, second, first],
        owners=[first_owner],
    )
    customer, _ = book.customer()
    (middle, _), (last, last_owner) = book.trader(), book.trader()
    account, held, other = book.inside(customer), book.inside(middle), book.inside(middle)
    debit = book.pay(account, held)
    book.pay(held, other, 98_000, day=1)
    book.pay(other, book.outside(last), 96_000, day=2)
    book.add(
        "T-09",
        "One company moves the money between its own two accounts",
        basis="Client answer Q5: a holder with two accounts is listed once, and tracing goes on",
        customer=customer,
        account=account,
        debit=debit,
        path=[customer, middle, last],
        owners=[last_owner],
    )


def _long_path(book: Book) -> None:
    """T-11: eight holders."""
    customer, _ = book.customer()
    others = [book.trader() for _ in range(7)]
    account = source = book.inside(customer)
    payments = []
    for day, (holder, _) in enumerate(others):
        target = book.outside(holder) if holder == others[-1][0] else book.inside(holder)
        payments.append(book.pay(source, target, AMOUNT - 500 * day, day=day))
        source = target
    book.add(
        "T-11",
        "The money passes eight holders",
        basis="POL-ALERT-2026 section 2 sets no limit on the length of the path",
        customer=customer,
        account=account,
        debit=payments[0],
        path=[customer, *(holder for holder, _ in others)],
        owners=[others[-1][1]],
    )
