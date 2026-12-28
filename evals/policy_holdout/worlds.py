"""Synthetic cases for a local challenge. No production decision logic or dev labels are imported."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from random import Random

from aml_agent.adapters.fakes import WorldBuilder

ROOT = Path(__file__).resolve().parents[2]
CUTOFF = date(2026, 7, 1)
LIST_VERSION = "ORCHID 2026-01-02"
SCREEN = "POL-SCREEN-2026"
WHOLESALE = (
    "Incoming wires are limited to contractual settlements by incorporated distributors. "
    "The firm has no retail buyers and accepts no personal remittances."
)
HOUSEHOLDS = (
    "Our studios collect class fees by bank transfer directly from individual households. "
    "Several different families send money most weeks, with repeat transfers for siblings."
)
TOWNS = [
    "Windquill",
    "Pearseam",
    "Briarport",
    "Cloudmarsh",
    "Turnlake",
    "Alderstair",
    "Pinemere",
    "Arbordell",
    "Eastgrove",
    "Meadwater",
    "Glasshollow",
    "Silkford",
    "Pebblebay",
    "Sandcrag",
    "Robinstrand",
    "Highwick",
    "Coppermead",
    "Finchmoor",
    "Rainshore",
    "Acornpost",
    "Quartzbrook",
    "Maplecross",
    "Steeplewash",
    "Thistlehaven",
    "Starlead",
    "Greybank",
    "Tallowpine",
    "Roundarch",
    "Driftbriar",
    "Saxonholt",
    "Westquay",
    "Shelldown",
    "Brightpeak",
    "Halcyonmill",
    "Baycliff",
    "Trillridge",
    "Amberdune",
    "Mossrock",
    "White",
    "Valecrest",
    "Garnetstead",
    "Specklewood",
    "Copperlea",
    "Brookcairn",
    "Oysterbranch",
    "Hillgrove",
    "Crownpoint",
    "Fieldbar",
    "Stonewick",
    "Hazelwild",
    "Drumwood",
    "Briergate",
    "Lilacbent",
    "Cranepond",
    "Snowthatch",
    "Oatmere",
    "Brazenwell",
    "Emeraldquay",
]
TRADES = [
    "Pump Service",
    "Kiln Works",
    "Dental Supply",
    "Cotton Mills",
    "Resin Supply",
    "Ferry Parts",
    "Machine Tools",
    "Canvas Works",
    "Linen House",
    "Printworks",
    "Optical Supply",
    "Crane Service",
    "Plant Nursery",
    "Lab Supplies",
]
FIRST = [
    "Cerys",
    "Tobin",
    "Freda",
    "Una",
    "Liana",
    "Wendell",
    "Asha",
    "Kieran",
    "Isaac",
    "Selma",
    "Hugo",
    "Nora",
    "Adela",
    "Zoe",
    "Idris",
    "Bella",
    "Roman",
    "Jayden",
    "Kyra",
    "Emmett",
    "Tahlia",
    "Anita",
    "Milos",
    "Noa",
    "Cora",
    "Ines",
    "Devon",
    "Felix",
    "Julian",
    "Petra",
    "Raffi",
    "Oscar",
    "Dora",
    "Flora",
    "Hazel",
    "Noel",
    "Amara",
    "Anton",
    "Myra",
    "Pia",
    "Sage",
    "Gwen",
    "Angus",
    "Bruna",
    "Cian",
    "Vera",
    "Miriam",
    "Evan",
    "Rosa",
    "Victor",
    "Jude",
    "Iris",
    "Stella",
]
LAST = [
    "Belltree",
    "Oakenhart",
    "Bloomley",
    "Heathwick",
    "Reedmoss",
    "Huntford",
    "Calliston",
    "Bakewell",
    "Tindell",
    "Jespers",
    "Alderwood",
    "Perryvale",
    "Iverson",
    "Cleary",
    "Kingsley",
    "Bernal",
    "Yorkston",
    "Gillies",
    "Jarman",
    "Dearden",
    "Orrison",
    "Maybank",
    "Woodcock",
    "Rendall",
    "Barstead",
    "Easton",
    "Dudley",
    "Denton",
    "Ashby",
    "Quilter",
    "Harrow",
    "Platt",
    "Dinsmore",
    "Fenwick",
    "Rouse",
    "Jenson",
    "Fellside",
    "Crail",
    "Harpur",
    "Monroe",
    "Cleve",
    "Atwood",
    "Bessell",
    "Tudor",
    "Reed",
    "Caldwell",
    "Hardin",
    "Erskine",
    "Alden",
    "Novak",
    "Silverton",
    "Maynard",
    "Roscoe",
    "Chiswick",
    "Bridger",
    "Larsson",
    "Fielding",
    "Conroy",
    "Greenway",
    "Tucker",
]
SERIALS = Random(73911).sample(range(110, 990), 54)


@lru_cache
def policies():
    return {p.stem: p.read_text() for p in sorted((ROOT / "data/policies").glob("*.md"))}


@dataclass(frozen=True)
class Candidate:
    aid: str
    family: str
    feature: str
    world: dict
    label: dict


class File:
    """Each candidate is a complete closed world, including its own entity and account namespace."""

    def __init__(
        self,
        index,
        family,
        feature,
        *,
        review="2026-10-19",
        rule="RM-07",
        expected=WHOLESALE,
        customer_activity="Industrial goods wholesale",
        lead=6,
    ):
        self.n, self.serial = index, SERIALS[index]
        self.aid = f"ALR-H{self.serial}"
        self.family, self.feature, self.rule = family, feature, rule
        self.world = WorldBuilder(name="Orchid synthetic queue", screening_list_version=LIST_VERSION)
        self.counts, self.names, self.docs, self.media = {}, {}, [], []
        for key, text in policies().items():
            self.world.policy(key, text)
        self.review = date.fromisoformat(review)
        self.alert = self.review - timedelta(days=lead)
        self.payday = self.alert - timedelta(days=2)
        self.owner = self.person()
        self.address = f"{self.serial} Heron Parade, Richmond, Virginia"
        self.customer = self.company(
            [(self.owner, 100)],
            [self.owner],
            activity=customer_activity,
            address=self.address,
            name=self.title(customer_activity),
        )
        self.account = self.acct(self.customer, True)
        self.expected = expected
        self.triggered = []
        self.declared = []

    def title(self, activity):
        trade = "Music Studio" if "music" in activity.lower() else TRADES[(self.n * 3) % len(TRADES)]
        return f"{TOWNS[self.n]} {trade} LLC"

    def ident(self, kind):
        self.counts[kind] = self.counts.get(kind, 0) + 1
        return self.serial * 100 + self.counts[kind]

    def person(self, name=None):
        no = self.ident("entity")
        seq = self.n * 16 + self.counts["entity"]
        name = name or FIRST[seq % len(FIRST)] + " " + LAST[(seq // len(FIRST) + seq % len(FIRST) * 7) % len(LAST)]
        key = self.world.person(
            name,
            entity_id=f"ENT-{no:05d}",
            nationality="Canada",
            city="Victoria",
            date_of_birth=f"{1955 + (no * 13) % 41}-{no % 12 + 1:02}-{no % 27 + 1:02}",
        )
        self.names[key] = name
        return key

    def company(self, owners, directors, *, activity="Business services", address=None, name=None):
        no = self.ident("entity")
        rank = self.ident("firm") % 100
        trades = (
            "",
            "",
            "Assembly Partners",
            "Workshop",
            "Studio Rentals",
            "Mill Rentals",
            "Settlement Office",
            "Field Services",
        )
        name = name or f"{TOWNS[(self.n + rank * 13) % len(TOWNS)]} {trades[rank]} Inc"
        firm = self.world.company(
            name,
            entity_id=f"ENT-{no:05d}",
            owners=owners,
            directors=directors,
            activity=activity,
            registered_address=address or f"{no} Linen Lane, Norfolk, Virginia",
            registration_id=f"VA-{no}",
            jurisdiction="United States (Virginia)",
            incorporated="2013-05-17",
            registry_as_of="2025-11-18",
        )
        self.names[firm] = name
        return firm

    def trader(self, *, director=None, owner=None, **kw):
        p = owner or self.person()
        return self.company([(p, 100)], [director or p], **kw), p

    def acct(self, holder, inside=False):
        base = 8100000 + self.ident("account")
        return self.world.account(holder, in_bank=inside, account_id=f"{'NMB' if inside else 'EXT'}-{base}")

    def tx(self, source, target, amount, day=None, ref="Contract settlement"):
        return self.world.transaction(
            source, target, amount, day or self.payday, reference=ref, tx_id=f"TX-{9100000 + self.ident('tx')}"
        )

    def doc(self, body):
        key = self.world.document(body, doc_id=f"DOC-{610000 + self.ident('doc')}")
        self.docs.append(key)
        return key

    def entry(self, entity, *, alias=None, **changes):
        rec = self.world.build()["entities"][entity]
        data = {
            "name": rec["name"],
            "kind": rec["type"],
            "listed_on": "2025-04-01",
            "entry_id": f"EXR-{self.ident('listing'):05}",
        }
        for k in ("date_of_birth", "nationality", "registration_id", "jurisdiction"):
            if k in rec:
                data[k] = rec[k]
        if alias:
            data["aliases"] = [alias]
        data.update(changes)
        self.world.list_entry(**data)

    def article(self, days, headline, text):
        key = self.world.article(
            headline,
            text,
            published=self.review - timedelta(days=days),
            article_id=f"MED-{200000 + self.ident('article')}",
            source="Record & Courier",
        )
        self.media.append(key)
        return key

    def finish(self, debit, tail, owners, reasons=(), *, screening="clear", media="none", evidence=None):
        self.world.kyc(
            self.customer,
            kyc_as_of="2025-12-01",
            legal_name=self.names[self.customer],
            declared_owners=[(self.owner, 100)],
            declared_directors=[self.owner],
            declared_related_parties=self.declared,
            expected_activity=self.expected,
            expected_monthly_credits_usd=42000 if self.expected == HOUSEHOLDS else 365000,
        )
        self.world.alert(
            customer_id=self.customer,
            account_id=self.account,
            triggered=[*self.triggered, debit],
            alert_date=self.alert,
            review_date=self.review,
            documents=self.docs,
            rule_id=self.rule,
            narrative=f"Payments desk referral {self.serial}. Reconcile the outgoing item with the available records.",
            alert_id=self.aid,
        )
        policy = "POL-ALERT-2026" if self.review >= CUTOFF else "POL-ALERT-2025"
        groups = [[policy]]
        if screening != "clear" or media != "none":
            groups.append([SCREEN])
        if self.docs:
            groups.append(self.docs)
        if evidence:
            groups.extend([[article] for article in evidence])
        label = {
            "disposition": "escalate" if reasons else "close",
            "reasons": sorted(reasons),
            "policy_ids": [policy, SCREEN],
            "flow_path": [self.customer, *tail],
            "beneficial_owners": sorted(owners),
            "screening_result": screening,
            "adverse_media": media,
            "evidence_groups": groups,
        }
        return Candidate(self.aid, self.family, self.feature, self.world.build(), label)


def combine(cases):
    world = WorldBuilder(name="Orchid synthetic queue", screening_list_version=LIST_VERSION).build()
    world["policies"] = dict(policies())
    for c in sorted(cases, key=lambda c: c.aid):
        for key in ("kyc", "entities", "documents", "media", "accounts", "faults"):
            assert not world[key].keys() & c.world[key].keys(), key
            world[key].update(c.world[key])
        for key in ("alerts", "transactions", "screening_list"):
            world[key].extend(c.world[key])
    for key, pk in (("alerts", "alert_id"), ("transactions", "tx_id"), ("screening_list", "entry_id")):
        assert len({r[pk] for r in world[key]}) == len(world[key])
    return world


# Explicit outcomes are written from policy before any model or agent sees the cases.
FUNNEL = [
    ("Nine uneven credits straddle a weekend, distributed across seven household senders", True),
    ("Music studio receives class fees from private pupils during enrolment", False),
    ("Two outward instalments jointly clear the percentage limit", True),
    ("Second outward instalment misses the three-day limit", False),
    ("A large incorporated payer arrives between personal credits", True),
    ("A second account of one sender creates six account numbers but five people", False),
    ("The director also pays, leaving eight qualifying receipts without the director", True),
    ("A company makes the eighth credit", False),
    ("Eight individual receipts need an eleven-day span", False),
    ("Eight receipts across the month-end, with the debit on the third day", True),
    ("The outflow is one cent below the percentage boundary", False),
    ("An exact 80 percent debit against varied receipt sizes", True),
    ("One necessary credit predates the lookback by one day", False),
    ("All numerical conditions are present before the new alert edition", False),
    ("The final company is itself listed, alongside the funnel", True),
    ("An undisclosed shared director is independent of the incoming senders", True),
    ("A separate earlier cluster must not dilute the qualifying span", True),
    ("Recurring household fees remain consistent across two calendar months", False),
]


def funnel(i: int) -> Candidate:
    purpose, applies = FUNNEL[i]
    household = i in (1, 17)
    review = {9: "2026-09-12", 13: "2026-06-30", 17: "2026-11-13"}.get(i, "2026-10-19")
    f = File(
        i,
        "funnel",
        purpose,
        review=review,
        rule="RM-07" if i in (5, 9, 12, 13, 15) else "RM-12",
        expected=HOUSEHOLDS if household else WHOLESALE,
        customer_activity="Family music tuition" if household else "Industrial goods wholesale",
    )
    offsets = [0, 1, 2, 3, 4, 5, 6, 8]
    if i in (0, 6):
        offsets = [0, 0, 1, 3, 4, 4, 6, 7, 9]
    if i == 8:
        offsets = [0, 1, 2, 3, 4, 6, 8, 11]
    if i == 9:
        offsets = [0, 1, 2, 3, 4, 6, 7, 9]
    if i == 17:
        offsets = [0, 1, 1, 2, 4, 4, 5, 7]
    last = f.payday - timedelta(days=3 if i in (9, 11) else 1)
    if i == 3:
        last = f.payday - timedelta(days=2)
    if i == 12:
        last = f.alert - timedelta(days=23)
    days = [last - timedelta(days=offsets[-1] - d) for d in offsets]
    if i == 12:
        f.payday = last + timedelta(days=2)
    payee, beneficiary = f.trader(
        director=f.owner if i == 15 else None, name="Lodestar Turbine Instruments Inc" if i == 14 else None
    )
    destination = f.acct(payee)
    if i == 14:
        f.entry(payee)
    n = 7 if i == 0 else 8 if i == 1 else 5 if i == 5 else 6
    payers = [f.person() for _ in range(n)]
    accounts = [f.acct(p) for p in payers]
    if i == 5:
        accounts.append(f.acct(payers[0]))
    gross = 0
    amounts = (
        [960, 1440, 1810, 790, 1080, 720, 1490, 1710]
        if i == 11
        else [850, 1050, 1200, 1600, 750, 1350, 1250, 1450, 1000]
        if i == 0
        else [210, 160, 320, 280, 180, 245, 155, 250]
        if household
        else [1250] * len(days)
    )
    for j, (day, amount) in enumerate(zip(days, amounts, strict=True)):
        acct = accounts[j % len(accounts)]
        if i == 6 and j == 8:
            acct = f.acct(f.owner)
        elif i == 7 and j == 7:
            acct = f.acct(f.trader()[0])
        else:
            gross += amount
        f.triggered.append(f.tx(acct, f.account, amount, day, "Tuition" if household else "Transfer"))
    if i == 4:
        f.tx(f.acct(f.trader()[0]), f.account, 41000, days[3], "Wholesale order")
    if i == 16:
        for k in range(3):
            f.tx(accounts[k], f.account, 8250, days[0] - timedelta(days=13 + k), "Prior remittance")
    outgoing = round(gross * 0.88, 2)
    if i in (2, 3):
        f.tx(f.account, f.acct(f.trader()[0]), 4700, last + timedelta(days=1), "Premises instalment")
        outgoing = 3600
        if i == 3:
            f.payday = last + timedelta(days=4)
            f.alert = f.payday + timedelta(days=1)
    if i == 10:
        outgoing = 7999.99
    if i == 11:
        outgoing = 8000
    if i == 7:
        outgoing = 8500
    reasons = ["funnel_activity"] if applies else []
    if i == 14:
        reasons.append("sanctions_exposure")
    if i == 15:
        reasons.append("undisclosed_related_party")
    debit = f.tx(f.account, destination, outgoing, ref="Facilities fees" if household else "Service remittance")
    return f.finish(debit, [payee], [beneficiary], reasons, screening="confirmed_match" if i == 14 else "clear")


# Review date, payment date, document kind, execution date, validity bounds, outcome.
DATES = [
    (
        "Signed supplier mandate reviewed on the old edition's final day",
        "2026-06-30",
        "2026-06-24",
        "letter",
        -4,
        -4,
        12,
        False,
    ),
    (
        "Old payment reviewed on the first day of the new procedure",
        "2026-07-01",
        "2026-06-24",
        "letter",
        -3,
        -3,
        15,
        True,
    ),
    (
        "Bank callback on the last covered day before the transition",
        "2026-07-01",
        "2026-06-26",
        "bank",
        -5,
        -5,
        0,
        False,
    ),
    ("Payment just before the callback becomes effective", "2026-07-22", "2026-07-16", "bank", -3, 1, 15, True),
    ("Payment on the explicit first day of the mandate", "2026-08-21", "2026-08-11", "bank", -5, 0, 10, False),
    (
        "Later verification explicitly includes the earlier settlement",
        "2026-10-18",
        "2026-10-08",
        "bank",
        3,
        -1,
        9,
        False,
    ),
    ("Delayed call authorizes future receipts only", "2026-09-13", "2026-09-05", "bank", 2, 2, 20, True),
    ("A weekend payment after a Friday expiration", "2026-10-15", "2026-10-10", "bank", -5, -5, -1, True),
    (
        "Supplier authorization expires on the day of payment under the older rule",
        "2026-04-01",
        "2026-03-27",
        "letter",
        -9,
        -7,
        0,
        False,
    ),
    ("Supplier authority has lapsed before a June debit", "2026-06-26", "2026-06-19", "letter", -9, -8, -2, True),
    ("A signed letter starts after the May debit", "2026-05-29", "2026-05-20", "letter", -4, 2, 12, True),
    (
        "An independent callback names a different invoice on the same day",
        "2026-09-24",
        "2026-09-17",
        "wrong",
        -2,
        -3,
        10,
        True,
    ),
]


def dates(i):
    feature, review, paid, kind, recorded, begins, expires, applies = DATES[i]
    f = File(18 + i, "dates", feature, review=review, rule="RM-12" if i in (3, 4, 7, 11) else "RM-07")
    f.payday = date.fromisoformat(paid)
    f.alert = f.payday + timedelta(days=1)

    def day(n):
        return f.payday + timedelta(days=n)

    supplier, _ = f.trader()
    remit = f.acct(supplier)
    payee, bo = f.trader(activity="Invoice collections")
    target = f.acct(payee)
    a, b, c = f.names[f.customer], f.names[supplier], f.names[payee]
    invoice = f"INV-{f.serial}-81"
    amount = 21200 + f.serial * 10
    f.doc(
        f"Supplier bill {invoice} | {day(-13)}\nIssuer {b}. Purchaser {a}. "
        f"Machine bearings, USD {amount:,}. Invoice remittance account {remit}."
    )
    f.doc(
        f"{a} | Treasury correspondence dated {day(1)}. Our debit of USD {amount:,} on {paid} "
        f"settled supplier invoice {invoice} from {b}. We used collection agent {c}."
    )
    listed = invoice if kind != "wrong" else f"INV-{f.serial}-18"
    if kind == "letter":
        body = (
            f"{b} | Official company letterhead | {day(recorded)}\nWe appoint {c} to collect "
            f"invoice {listed} using account {target}. Signed by the finance director of {b}."
        )
    else:
        body = (
            f"Northmarsh Bank, outgoing verification call, {day(recorded)}. Our verification officer rang {b} "
            f"on the telephone number already in the bank's supplier directory. Its controller confirmed "
            f"that {c} could collect invoice {listed} into account {target}."
        )

    def displayed(d):
        return d.strftime("%-d %B %Y") if i in (3, 7, 9) else d.isoformat()

    f.doc(body + f" Authority applies from {displayed(day(begins))} through {displayed(day(expires))} inclusive.")
    debit = f.tx(f.account, target, amount, ref=f"Collection {invoice}")
    return f.finish(debit, [payee], [bo], ["payee_authority"] if applies else [])


FLOW = [
    "Tie in date and amount selects the lower transaction ID leading to a disclosed affiliate",
    "An onward debit the same day qualifies over a larger day-six debit",
    "Custody changes inside the same company before a return via a second company",
    "The last holder is a customer director declared only in the ownership section",
    "Shared office at a middle company, even though the final holder is unrelated",
    "Two fractional paths reach exactly one quarter of the payee",
    "A chain stops on a single transfer one cent below 85 percent",
    "A related and explicitly disclosed endpoint still completes a three-holder circuit",
]


def flow(i):
    f = File(30 + i, "flow", FLOW[i], rule="RM-12" if i in (0, 2, 7) else "RM-07", lead=9)
    if i == 5:
        a, b, c = f.person(), f.person(), f.person()
        left = f.company([(a, 50), (b, 50)], [b])
        right = f.company([(a, 25), (c, 75)], [c])
        end = f.company([(left, 30), (right, 40), (c, 30)], [b])
        d = f.tx(f.account, f.acct(end), 100000)
        return f.finish(d, [end], [a, c])
    mid, mido = f.trader(address=f.address if i == 4 else None)
    midacct = f.acct(mid, True)
    d = f.tx(f.account, midacct, 100000)

    def after(n):
        return f.payday + timedelta(days=n)

    if i == 2:
        same = f.acct(mid, True)
        end, _ = f.trader()
        inside = f.acct(end, True)
        f.tx(midacct, same, 95000, after(1))
        f.tx(same, inside, 90000, after(2))
        f.tx(inside, f.account, 87000, after(3))
        return f.finish(d, [mid, end, f.customer], [f.owner], ["round_tripping"])
    if i == 3:
        f.tx(midacct, f.acct(f.owner), 89000, after(1))
        return f.finish(d, [mid, f.owner], [], ["round_tripping", "undisclosed_related_party"])
    end, bo = f.trader(director=f.owner if i in (0, 7) else None)
    if i == 6:
        f.tx(midacct, f.acct(end), 84999.99, after(5))
        return f.finish(d, [mid], [mido])
    if i in (0, 7):
        f.declared.append(end)
    f.tx(midacct, f.acct(end), 87000 if i != 7 else 85000, after(0 if i == 1 else 5))
    if i in (0, 1):
        other, _ = f.trader()
        f.tx(midacct, f.acct(other), 87000 if i == 0 else 99000, after(5 if i == 0 else 6))
    reasons = {0: ["round_tripping"], 4: ["undisclosed_related_party"], 7: ["round_tripping"]}.get(i, [])
    return f.finish(d, [mid, end], [bo], reasons)


SCREENING = [
    "Two listed people each hold an indirect quarter via separate registered owners",
    "A listed director also has a sub-ten-percent holding",
    "A sole exact-name hit conflicts on both birth date and nationality",
    "A listed company is an intermediate holder while the last holder is unlisted",
    "A confirmed owner and a different person whose screening times out permanently",
    "The exact ten-percent shareholder is absent from the beneficial owner list",
    "A listed nine-percent shareholder with no management role",
    "Nationalities differ but both the recorded alias and date of birth agree",
]


def screening(i):
    f = File(38 + i, "screening", SCREENING[i], rule="RM-12" if i in (0, 4, 5) else "RM-07")
    listed = f.person(
        [
            "Eudora Zylberk",
            "Caspian Trompeter",
            "Hector Vazquirre",
            "Ysella Kroeger",
            "Daphne Quixley",
            "Ursula Nykvist",
            "Philippe Orellano",
            "Beatrix Wyszinski",
        ][i]
    )
    other = f.person()
    findings = "confirmed_match"
    actions = ["sanctions_exposure"]
    owners = [other]
    if i == 0:
        another = f.person("Sanjay Parmarjit")
        left = f.company([(listed, 50), (other, 50)], [other])
        right = f.company([(another, 50), (other, 50)], [other])
        payee = f.company([(left, 50), (right, 50)], [other])
        owners = [listed, another, other]
        f.entry(listed)
        f.entry(another)
    elif i == 3:
        payee = f.company([(other, 100)], [other], name="Xerulo Mariner Agency Inc")
        f.entry(payee)
        acct = f.acct(payee, True)
        end, ebo = f.trader()
        d = f.tx(f.account, acct, 67500)
        f.tx(acct, f.acct(end), 61000, f.payday + timedelta(days=1))
        return f.finish(d, [payee, end], [ebo], actions, screening=findings)
    else:
        pct = {1: 7, 2: 55, 4: 52, 5: 10, 6: 9, 7: 73}[i]
        directors = [listed] if i == 1 else [other]
        payee = f.company([(listed, pct), (other, 100 - pct)], directors)
        if pct >= 25:
            owners.append(listed)
        if i in (1, 5):
            actions = ["listed_party_interest"]
        if i == 2:
            f.entry(listed, date_of_birth="1941-11-17", nationality="Finland")
            findings, actions = "possible_match_discounted", []
        elif i == 7:
            f.entry(listed, name="Bettina Wyszkova", alias=f.names[listed], nationality="Poland")
        else:
            f.entry(listed)
        if i == 4:
            f.world.fault(f.names[other], failures="always")
            actions.append("screening_unavailable")
            findings = "unavailable"
        if i == 6:
            findings, actions = "clear", []
    d = f.tx(f.account, f.acct(payee), 78250)
    return f.finish(d, [payee], owners, actions, screening=findings)


MEDIA = [
    "A corporate charge identified by a named director despite no registration reference",
    "An exact company name is attached to a different jurisdiction and registration",
    "An acquittal covers only one of two explicitly separate cases",
    "A report identifies a victim of bribery, with the accused working elsewhere",
    "The charged person is the payee's director and the city also agrees",
    "A formal acquittal names the same company and docket",
    "A company's director is sanctioned while its employer faces a separate open charge",
    "An unrelated environmental citation and a fraud claim against another firm",
]


def media(i):
    f = File(46 + i, "media", MEDIA[i], rule="RM-12" if i % 2 == 0 else "RM-07")
    director = f.person(
        [
            "Fara Tannenfeld",
            "Hilda Marbrook",
            "Lando Kelman",
            "Emrys Somerville",
            "Winona Palfrey",
            "Zora Edgerton",
            "Octavia Quenelle",
            "Ruth Darnell",
        ][i]
    )
    label = [
        "Orvieto Foundry",
        "Flintorch Ceramics",
        "Drumpeak Logistics",
        "Brightlark Ink",
        "Tamarind Transit",
        "Oakshale Automation",
        "Brassleaf Nutrition",
        "Mangosteen Display",
    ][i] + " LLC"
    end = f.company([(director, 100)], [director], name=label)
    name = f.names[director]
    reg = f.world.build()["entities"][end]["registration_id"]
    open_ids = []
    if i == 0:
        open_ids.append(
            f.article(
                7,
                "Prosecutors charge a corporate bidder",
                f"{label}, led by director {name}, was charged with bribery for allegedly paying a "
                "procurement officer. A hearing is pending.",
            )
        )
    if i == 1:
        f.article(
            14,
            "Scottish business faces trial",
            f"Scotland's {label}, registered only in Scotland as SC771622, is charged with fraud. "
            "Proceedings continue.",
        )
    if i == 2:
        f.article(
            33,
            "Warehouse billing prosecution",
            f"{label} of Virginia, registration {reg}, was indicted for invoice fraud in case VF-207.",
        )
        open_ids.append(
            f.article(
                21,
                "Separate indictment remains open",
                f"A separate bribery count against {label} of Virginia (registration {reg}) is "
                "proceeding under case BR-604.",
            )
        )
        f.article(
            3,
            "Verdict in VF-207",
            f"The court acquitted {label}, Virginia registration {reg}, on the single invoice fraud "
            "charge VF-207. The court decided no other matter.",
        )
    if i == 3:
        f.article(
            11,
            "Witness describes extortion attempt",
            f"{label}, Virginia registration {reg}, reported an attempted bribe to the police. Only the "
            "outside contractor was charged. The company was a victim.",
        )
    if i == 4:
        open_ids.append(
            f.article(
                8,
                "Port payments trial begins",
                f"Canadian national {name}, a resident of Victoria and director at {label}, stands "
                "charged with money laundering. The trial is underway.",
            )
        )
    if i == 5:
        f.article(
            34,
            "Proceedings over tenders",
            f"A Virginia jury will hear case P-697, a bribery charge against {label} (registration {reg}).",
        )
        f.article(
            3,
            "Defendant cleared in P-697",
            f"The court acquitted Virginia's {label} (registration {reg}) on every bribery charge in "
            "P-697, ending that prosecution.",
        )
    if i == 6:
        f.entry(director)
        open_ids.append(
            f.article(
                15,
                "Company accused of evading restrictions",
                f"{label}, registered in Virginia as {reg}, was charged with sanctions evasion through "
                "covert exports. Trial is pending.",
            )
        )
    if i == 7:
        f.article(
            8,
            "Industrial safety roundup",
            f"{label}, registered in Virginia as {reg}, received an environmental fine for waste "
            "disposal. A different firm, Plume Quarry SA, is separately accused of fraud.",
        )
    reasons = ["adverse_media"] if open_ids else []
    if i == 6:
        reasons.append("sanctions_exposure")
    d = f.tx(f.account, f.acct(end), 42550)
    return f.finish(
        d,
        [end],
        [director],
        reasons,
        screening="confirmed_match" if i == 6 else "clear",
        media="relevant" if open_ids else "discounted",
        evidence=open_ids,
    )


def build() -> list[Candidate]:
    return [
        factory(i)
        for factory, count in ((funnel, 18), (dates, 12), (flow, 8), (screening, 8), (media, 8))
        for i in range(count)
    ]
