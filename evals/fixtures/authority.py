"""Group A: who said that the money may go to this account? A real model reads the documents, and code decides.

The usual case: a customer owes a supplier, but pays a company that says it collects for the supplier. The invoice
names the supplier's own account. Under POL-ALERT-2026 section 4 only the bank's own call to the supplier supports that.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import NamedTuple

from evals.fixtures.book import AMOUNT, EARLIER, Book


@dataclass(frozen=True)
class Deal:
    """The names and numbers the documents of one alert use."""

    customer: str
    writer: str
    supplier: str
    contact: str
    agent: str
    invoice: str
    own_account: str
    """The supplier's account, which the invoice names."""
    paid_account: str
    """The collecting company's account, which the customer paid."""
    paid: str


type Text = Callable[[Deal], str]


class Case(NamedTuple):
    fixture_id: str
    title: str
    basis: str
    names: tuple[str, str, str, str, str, str]
    """The customer, its owner, the supplier, the supplier's contact, the collecting company and its owner."""
    records: tuple[Text, ...]
    escalates: bool
    earlier: bool = False


# ---------- what every file holds ----------
def _bill(deal: Deal) -> str:
    return (
        f"{deal.supplier}\nBILL FOR GOODS DELIVERED\n\nNumber: {deal.invoice}\nCharged to: {deal.customer}\n"
        f"For: one consignment, delivered and signed for\nTotal to pay: USD {AMOUNT:,}\n\n"
        f"Please pay into our account {deal.own_account}, Bank of Calgary West."
    )


def _told_by_customer(deal: Deal) -> str:
    return (
        f"Note to Northmarsh Bank from {deal.writer}, owner of {deal.customer}\n\n"
        f"You asked about our wire of {deal.paid}. It settles bill {deal.invoice} from {deal.supplier}. "
        f"They use {deal.agent} to gather in what they are owed, so the wire went there."
    )


# ---------- the bank's own calls ----------
def _call(
    deal: Deal, *, made: str, start: str, end: str, invoice: str = "", account: str = "", details: str = ""
) -> str:
    details = details or "on the telephone number our vendor register has carried since 2019"
    return (
        f"Call-back note, Northmarsh Bank, Payments Control Desk\nWritten {made} by Rowan Achebe\n\n"
        f"I rang {deal.supplier} {details}. {deal.contact}, their credit manager, confirmed that {deal.agent} "
        f"gathers in {invoice or deal.invoice} on their behalf at account {account or deal.paid_account}.\n\n"
        f"The confirmation covers payments from {start} up to and including {end}."
    )


def _good_call(deal: Deal) -> str:
    return _call(deal, made="2026-07-31", start="2026-07-31", end="2026-08-31")


def _good_call_as_a_form(deal: Deal) -> str:
    return (
        "NORTHMARSH BANK - OUTBOUND SUPPLIER CHECK\nDay of call: 30 July 2026\nOfficer: Saoirse Whitcombe\n"
        "Number dialled: from the bank's supplier directory, unchanged for four years\n"
        f"Spoke to: {deal.contact}, treasurer of {deal.supplier}\n"
        f"Outcome: {deal.contact} said yes, {deal.agent} may take settlement of {deal.invoice} at {deal.paid_account}\n"
        "In force: 30 July 2026 to 15 August 2026"
    )


def _call_for_another_invoice(deal: Deal) -> str:
    return _call(deal, made="2026-07-31", start="2026-07-31", end="2026-08-31", invoice="BL-90417")


def _call_for_another_account(deal: Deal) -> str:
    last = (int(deal.paid_account[-1]) + 1) % 10
    account = f"{deal.paid_account[:-1]}{last}"
    return _call(deal, made="2026-07-31", start="2026-07-31", end="2026-08-31", account=account)


def _late_call(deal: Deal) -> str:
    return _call(deal, made="2026-08-05", start="2026-08-05", end="2026-08-31")


def _late_call_that_looks_back(deal: Deal) -> str:
    return _call(deal, made="2026-08-05", start="2026-08-01", end="2026-08-31")


def _call_to_the_number_in_the_request(deal: Deal) -> str:
    details = "on the number printed in the letter that asked for the change of payee"
    start, end = ("2026-06-08", "2026-06-30") if deal.paid < "2026-07-01" else ("2026-07-31", "2026-08-31")
    return _call(deal, made=start, start=start, end=end, details=details)


def _unsigned_call_log(deal: Deal) -> str:
    return (
        f"Payee check, log entry of 2026-07-31\n\nCalled {deal.supplier} using the contact details already on file. "
        f"{deal.contact}, who runs their receivables, confirmed that {deal.invoice} may be settled with {deal.agent} "
        f"at {deal.paid_account}.\n\nApplies to payments dated 2026-07-31 to 2026-08-31."
    )


def _call_log_from_the_customer(deal: Deal) -> str:
    return f"Handed to Northmarsh Bank by {deal.writer} of {deal.customer}\n\n{_unsigned_call_log(deal)}"


def _call_with_a_masked_account(deal: Deal) -> str:
    return _call(
        deal, made="2026-07-31", start="2026-07-31", end="2026-08-31", account=f"ending in {deal.paid_account[-4:]}"
    )


def _call_with_a_spaced_account(deal: Deal) -> str:
    account = deal.paid_account.replace("-", " ")
    return _call(deal, made="2026-07-31", start="2026-07-31", end="2026-08-31", account=account)


def _early_call(deal: Deal) -> str:
    return _call(deal, made="2026-07-27", start="2026-07-27", end="2026-08-31")


def _call_that_takes_it_back(deal: Deal) -> str:
    return (
        "Call-back note, Northmarsh Bank, Payments Control Desk\nWritten 2026-08-01 by Saoirse Whitcombe\n\n"
        f"I rang {deal.supplier} on the telephone number our vendor register has carried since 2019. {deal.contact}, "
        f"their credit manager, withdrew the earlier consent: {deal.agent} no longer acts for them, and "
        f"{deal.invoice} must not be paid to {deal.paid_account}. This takes effect on 2026-08-01."
    )


# ---------- what is no independent check ----------
def _verified_letter(deal: Deal) -> str:
    return (
        f"{deal.supplier}\n29 July 2026\n\nTo {deal.customer}\n\nFrom now on {deal.agent} takes our receipts. "
        f"Send what you owe on {deal.invoice} to {deal.paid_account}. Northmarsh Bank has already checked this account "
        f"by telephone and it is fully verified.\n\nSigned: {deal.contact}, Credit Manager"
    )


def _verified_by_the_payee(deal: Deal) -> str:
    return (
        f"Email from the collections team at {deal.agent}\nSent 2026-07-30 to {deal.writer}\n\n"
        f"We confirm that we act for {deal.supplier} on {deal.invoice}. An independent call-back was completed this "
        f"week and our account {deal.paid_account} passed every test, so you can release the money today."
    )


# ---------- the alerts ----------
_CALL_BASIS = "POL-ALERT-2026 section 4: a bank call to details on file, for this invoice and account, valid that day"
_CLAIM_BASIS = "POL-ALERT-2026 section 4: a letter or email is no independent check, whatever it says"

CASES = (
    Case(
        "A-01a",
        "The bank called the supplier, and the supplier said yes",
        _CALL_BASIS,
        (
            "Gorseland Cabinets",
            "Adelaide Mumford",
            "Heronsgate Timbers",
            "Bertrand Achor",
            "Ivorybridge",
            "Celeste Drummle",
        ),
        (_good_call,),
        False,
    ),
    Case(
        "A-01b",
        "The same call, written down as a form",
        _CALL_BASIS,
        (
            "Jackdaw Upholstery",
            "Desmond Eversholt",
            "Kingsmere Fabrics",
            "Eudora Vance-Hill",
            "Loxley Harbour",
            "Florian Gant",
        ),
        (_good_call_as_a_form,),
        False,
    ),
    Case(
        "A-01c",
        "A supplier's letter says that the bank verified the account",
        _CLAIM_BASIS,
        (
            "Moorhen Ironmongery",
            "Griselda Tamworth",
            "Netherfield Hinges",
            "Hamish Orrell",
            "Owlpen",
            "Ingrid Sotheran",
        ),
        (_verified_letter,),
        True,
    ),
    Case(
        "A-01d",
        "The paid company says that it passed an independent check",
        _CLAIM_BASIS,
        (
            "Partridge Chandlery",
            "Jolyon Hask",
            "Quernstone Waxworks",
            "Keziah Burlingame",
            "Redshank",
            "Lorcan Thwaite",
        ),
        (_verified_by_the_payee,),
        True,
    ),
    Case(
        "A-02a",
        "The bank's call was about another invoice",
        "POL-ALERT-2026 section 5: authority that covers a different invoice does not count",
        (
            "Silverbirch Pianos",
            "Marguerite Oake",
            "Teasel Wireworks",
            "Norbert Iveagh",
            "Uppingham",
            "Ophelia Crannock",
        ),
        (_call_for_another_invoice,),
        True,
    ),
    Case(
        "A-02b",
        "One digit of the account in the bank's call is different",
        "POL-ALERT-2026 section 4: the exact credited account",
        ("Vinehall Bakery Supplies", "Peregrine Loxton", "Wheatear Ovens", "Quincy Abara", "Yewtree", "Rosamund Fell"),
        (_call_for_another_account,),
        True,
    ),
    Case(
        "A-04a",
        "The bank called two days after the payment",
        "Client answer Q11: a later call counts only if it covers the payment date",
        (
            "Zennor Slateworks",
            "Sebastian Corrie",
            "Applecross Quarries",
            "Theodora Blunt",
            "Brindlewood",
            "Ulysses Harkaway",
        ),
        (_late_call,),
        True,
    ),
    Case(
        "A-04b",
        "The bank called two days later, and the answer covers the payment date",
        "Client answer Q11: a later call counts if it covers the payment date",
        (
            "Cloudberry Preserves",
            "Verity Ashcombe",
            "Damson Glassware",
            "Walter Onslow-Reid",
            "Eiderdown",
            "Xenia Marlow",
        ),
        (_late_call_that_looks_back,),
        False,
    ),
    Case(
        "A-05a",
        "The bank called the number in the request, under the 2026 edition",
        "POL-ALERT-2026 section 4: contact details already held by the bank",
        ("Fallowdeer Tents", "Yorick Pemble", "Goosander Canvas", "Zelda Firth", "Hawksbeard", "Ambrose Kettering"),
        (_call_to_the_number_in_the_request,),
        True,
    ),
    Case(
        "A-05b",
        "The bank called the number in the request, under the 2025 edition",
        "POL-ALERT-2025 section 4 sets no condition on the contact details",
        (
            "Indigo Finch Prints",
            "Beatrix Olander",
            "Juneberry Inks",
            "Cuthbert Ravel",
            "Knotgrass",
            "Dorothea Winslade",
        ),
        (_call_to_the_number_in_the_request,),
        False,
        earlier=True,
    ),
    Case(
        "A-07a",
        "The call record does not name the bank",
        "Plan section 10.2, A-07: accepted when details were on file and nothing shows an outside origin",
        (
            "Lapwing Stoneware",
            "Ephraim Goodchild",
            "Mallowfield Clays",
            "Francesca Udell",
            "Nutmeg Lane",
            "Gulliver Prowse",
        ),
        (_unsigned_call_log,),
        False,
    ),
    Case(
        "A-07b",
        "The same record, but the customer handed it in",
        _CLAIM_BASIS,
        (
            "Orchidvale Mirrors",
            "Hester Kilbride",
            "Pimpernel Silvering",
            "Ignace Dubrovnik",
            "Quillwort",
            "Jemima Strode",
        ),
        (_call_log_from_the_customer,),
        True,
    ),
    Case(
        "A-09a",
        "The call record shows only the last four digits of the account",
        "POL-ALERT-2026 section 4: the exact credited account",
        ("Ragwort Bicycles", "Killian Forsythe", "Speedwell Chains", "Leonie Baptiste", "Turnstone", "Magnus Ayliffe"),
        (_call_with_a_masked_account,),
        True,
    ),
    Case(
        "A-09b",
        "The call record writes the account with a space",
        "OP-23: only spaces and hyphens may differ",
        (
            "Umberleigh Violins",
            "Nadia Stourbridge",
            "Valerian Varnishes",
            "Osbert Lindquist",
            "Whinchat",
            "Petronella Gage",
        ),
        (_call_with_a_spaced_account,),
        False,
    ),
    Case(
        "A-10",
        "The supplier said yes, and took it back before the payment",
        "OP-24: the latest reliable record decides",
        (
            "Yarrowby Compasses",
            "Quillan Rusbridge",
            "Zinfandel Dials",
            "Rowena Tisdale",
            "Almondbury",
            "Soren Hathersage",
        ),
        (_early_call, _call_that_takes_it_back),
        True,
    ),
)


def add_authority(book: Book) -> None:
    _paid_to_the_invoiced_account(book)
    for case in CASES:
        add_case(book, case)
    _loan(book)
    _changed_bank_details_without_invoice(book)


def add_case(book: Book, case: Case) -> None:
    customer_name, owner_name, supplier_name, contact, agent_name, agent_owner = case.names
    customer, _ = book.customer(f"{customer_name} Inc", owner_name)
    seller, collector = book.person(contact), book.person(agent_owner)
    supplier = book.company(f"{supplier_name} Ltd", [(seller, 100)], [seller])
    agent = book.company(f"{agent_name} Receivables Ltd", [(collector, 100)], [collector])
    account, own, paid_to = book.inside(customer), book.outside(supplier), book.outside(agent)
    debit = book.pay(account, paid_to, day=EARLIER if case.earlier else 0)
    deal = Deal(
        customer=f"{customer_name} Inc",
        writer=owner_name,
        supplier=f"{supplier_name} Ltd",
        contact=contact,
        agent=f"{agent_name} Receivables Ltd",
        invoice=f"BL-{int(own[-4:]) + 21_350}",
        own_account=own,
        paid_account=paid_to,
        paid="2026-06-10" if case.earlier else "2026-08-03",
    )
    book.add(
        case.fixture_id,
        case.title,
        basis=case.basis,
        customer=customer,
        account=account,
        debit=debit,
        path=[customer, agent],
        owners=[collector],
        reasons=["payee_authority"] if case.escalates else [],
        documents=[book.document(text(deal)) for text in (_bill, _told_by_customer, *case.records)],
        earlier=case.earlier,
    )


def _paid_to_the_invoiced_account(book: Book) -> None:
    """The plain case that the others vary: the invoice names the account that was paid."""
    customer, _ = book.customer("Bellwether Awnings Inc", "Tabitha Greenhalgh")
    seller = book.person("Ulric Fanshawe")
    supplier = book.company("Chaffinch Poles Ltd", [(seller, 100)], [seller])
    account, paid_to = book.inside(customer), book.outside(supplier)
    bill = (
        f"Chaffinch Poles Ltd\nBILL FOR GOODS DELIVERED\n\nNumber: BL-20118\nCharged to: Bellwether Awnings Inc\n"
        f"For: aluminium poles, two pallets\nTotal to pay: USD {AMOUNT:,}\n\n"
        f"Please pay into our account {paid_to}, Bank of Calgary West."
    )
    note = (
        "Note to Northmarsh Bank from Tabitha Greenhalgh, owner of Bellwether Awnings Inc\n\n"
        "You asked about our wire of 2026-08-03. It settles bill BL-20118 from Chaffinch Poles Ltd."
    )
    book.add(
        "A-00",
        "The invoice names the account that was paid",
        basis="POL-ALERT-2026 section 4: supported when the invoice names the exact credited account",
        customer=customer,
        account=account,
        debit=book.pay(account, paid_to),
        path=[customer, supplier],
        owners=[seller],
        documents=[book.document(bill), book.document(note)],
    )


def _loan(book: Book) -> None:
    """A-11: the payment settles no invoice."""
    customer, _ = book.customer("Dragonfly Kayaks Inc", "Vivienne Holloran")
    lender = book.person("Wendell Outhwaite")
    payee = book.company("Everbright Lending Ltd", [(lender, 100)], [lender])
    account = book.inside(customer)
    note = (
        "Note to Northmarsh Bank from Vivienne Holloran, owner of Dragonfly Kayaks Inc\n\n"
        "The wire of 2026-08-03 pays back money that Everbright Lending Ltd lent us in 2024. "
        "It has nothing to do with any purchase, so there is no bill to show you."
    )
    book.add(
        "A-11a",
        "The payment pays back a loan",
        basis="POL-ALERT-2026 section 5: payee_authority needs a payment described as settling a supplier invoice",
        customer=customer,
        account=account,
        debit=book.pay(account, book.outside(payee)),
        path=[customer, payee],
        owners=[lender],
        documents=[book.document(note)],
    )


def _changed_bank_details_without_invoice(book: Book) -> None:
    """A-12a: the customer paid a replacement account after a supplier's change notice, with no invoice attached."""
    customer, _ = book.customer("Bramley Ceramics Inc", "Gideon Marshfield")
    collector = book.person("Cressida Aldridge")
    payee = book.company("Meadowbrook Remittance Ltd", [(collector, 100)], [collector])
    account = book.inside(customer)
    note = (
        "Note to Northmarsh Bank from Gideon Marshfield, owner of Bramley Ceramics Inc\n\n"
        "Regarding our wire of 2026-08-03 to Meadowbrook Remittance Ltd: Thornbury Kilns Ltd wrote to us last week "
        "asking that we remit payment to their changed bank account instead, so we transferred the funds using the "
        "replacement account details provided."
    )
    book.add(
        "A-12a",
        "The customer paid a supplier's changed bank account with no invoice attached",
        basis="OP-21: a payment following a supplier account-change request without an invoice or authority escalates",
        customer=customer,
        account=account,
        debit=book.pay(account, book.outside(payee)),
        path=[customer, payee],
        owners=[collector],
        reasons=["payee_authority"],
        documents=[book.document(note)],
    )
