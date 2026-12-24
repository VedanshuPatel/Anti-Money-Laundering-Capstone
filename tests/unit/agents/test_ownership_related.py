"""Related parties, disclosure, direct links and KYC differences (plan section 6.2; O-06, O-07, O-08, O-11, B-08)."""

import pytest

from aml_agent.contracts import KycDifference, NotFound
from tests.unit.agents._ownership_worlds import (
    BOTH_EDITIONS,
    ON_2025,
    ON_2025_LATE,
    ON_2026,
    Case,
    PatchyBank,
    bases,
    codes,
    disclosed,
)

BY_EDITION = pytest.mark.parametrize("on", [pytest.param(ON_2025, id="2025"), pytest.param(ON_2026, id="2026")])


def _payee(held_by=(("P", 100),), run_by=("PD",), *, address=None, **customer):
    """X is the payee. Keywords such as `owners`, `directors` and `kyc` describe the customer."""
    case = Case(**customer)
    case.people("P", "PD")
    case.company("X", held_by, run_by, address=address)
    return case


# ---------- O-06: each basis by itself ----------
@BY_EDITION
async def test_unconnected_holder_is_not_related(on):
    assert bases(await _payee().run("X", on=on)) == {}


@BY_EDITION
async def test_shared_director_is_related(on):
    assert bases(await _payee(run_by=["DIR"]).run("X", on=on)) == {"X": ["director"]}


@BY_EDITION
async def test_shared_owner_of_25_percent_is_related(on):
    assert bases(await _payee([("OWN", 25), ("P", 75)]).run("X", on=on)) == {"X": ["owner"]}


@BY_EDITION
async def test_shared_owner_below_25_percent_is_not_related(on):
    assert bases(await _payee([("OWN", 24.99), ("P", 75.01)]).run("X", on=on)) == {}


@BY_EDITION
async def test_shared_registered_address_is_related(on):
    assert bases(await _payee(address="1, customer road.").run("X", on=on)) == {"X": ["address"]}


async def test_every_basis_found_is_recorded():
    case = _payee([("OWN", 100)], ["DIR"], address="1 Customer Road")

    assert bases(await case.run("X")) == {"X": ["director", "owner", "address"]}


async def test_missing_addresses_are_flagged_and_not_compared():
    case = _payee()
    world = case.data()
    for entity_id in ("CUST", "X"):
        del world["entities"][entity_id]["registered_address"]

    findings = await case.run("X", bank=PatchyBank(world, None))

    assert (bases(findings), codes(findings).count("registered_address_missing")) == ({}, 2)


async def test_customer_at_the_end_of_the_path_is_not_related_to_itself():
    assert bases(await _payee().run("X", "CUST")) == {}


async def test_related_party_in_the_middle_of_the_path_is_found():
    case = _payee(run_by=["DIR"])
    case.company("Y", [("P", 100)])

    assert bases(await case.run("X", "Y")) == {"X": ["director"]}


# ---------- OP-07: effective in the 2026 edition, direct in the 2025 edition ----------
@pytest.mark.parametrize(("on", "expected"), [(ON_2025, {}), (ON_2026, {"X": ["owner"]})])
async def test_shared_owner_through_a_holding_company(on, expected):
    case = _payee([("H", 50), ("P", 50)])
    case.company("H", [("OWN", 50), ("PD", 50)])

    assert bases(await case.run("X", on=on)) == expected


@pytest.mark.parametrize(("on", "expected"), [(ON_2025, {"X": ["owner"]}), (ON_2026, {})])
async def test_shared_owner_that_is_a_company(on, expected):
    """Four people hold a quarter of H each, so no person reaches 25 percent of X or of the customer."""
    case = _payee([("H", 50), ("P", 50)], owners=(("H", 50), ("OWN", 50)))
    case.people("Q1", "Q2", "Q3", "Q4")
    case.company("H", [(q, 25) for q in ("Q1", "Q2", "Q3", "Q4")])

    assert bases(await case.run("X", on=on)) == expected


# ---------- O-07, Q7: the customer's own owner or director receives the money ----------
@BY_EDITION
async def test_person_who_directs_the_customer_is_related(on):
    assert bases(await _payee().run("X", "DIR", on=on)) == {"DIR": ["director"]}


@BY_EDITION
@pytest.mark.parametrize(
    ("pct", "expected"), [pytest.param(25, {"P": ["owner"]}, id="25"), pytest.param(24.99, {}, id="24.99")]
)
async def test_person_who_owns_the_customer_is_related_from_25_percent(pct, expected, on):
    case = _payee(owners=(("P", pct), ("OWN", 100 - pct)))

    assert bases(await case.run("P", on=on)) == expected


@pytest.mark.parametrize(("on", "expected"), [(ON_2025, {}), (ON_2026, {"P": ["owner"]})])
async def test_person_who_owns_the_customer_through_a_holding_company(on, expected):
    case = _payee(owners=(("H", 50), ("OWN", 50)))
    case.company("H", [("P", 60), ("PD", 40)])

    assert bases(await case.run("P", on=on)) == expected


async def test_small_owner_who_directs_the_customer_is_related():
    case = _payee(owners=(("P", 8), ("OWN", 92)), directors=("P",))

    assert bases(await case.run("P")) == {"P": ["director"]}


# ---------- direct links ----------
def _links(findings):
    return [(link.entity_id, link.relation.value, link.pct) for link in findings.direct_links]


async def test_small_owner_on_the_path_is_a_direct_link():
    case = _payee(owners=(("P", 8), ("OWN", 92)))

    assert _links(await case.run("P")) == [("P", "owns_customer", 8)]


async def test_parent_company_on_the_path_is_a_direct_link():
    case = _payee(owners=(("X", 60), ("OWN", 40)))

    assert _links(await case.run("X")) == [("X", "owns_customer", 60)]


async def test_unread_parent_company_is_not_classified_as_person_related_owner_in_2025():
    case = _payee(owners=(("X", 60), ("OWN", 40)))
    # Simulate an unreadable entity lookup for parent company X so ownership cannot treat it as a person.
    bank = PatchyBank(case.data(), NotFound("X"), ("get_entity", "X"))

    findings = await case.run("X", on=ON_2025, bank=bank)

    assert bases(findings) == {}


async def test_subsidiary_on_the_path_is_a_direct_link():
    assert _links(await _payee([("CUST", 100)]).run("X")) == [("X", "owned_by_customer", 100)]


async def test_director_on_the_path_is_a_direct_link():
    assert _links(await _payee().run("DIR")) == [("DIR", "directs_customer", None)]


# ---------- disclosure ----------
DISCLOSURE = [
    pytest.param({"declared_related_parties": ["P"]}, True, True, id="related-party-list"),
    pytest.param({"declared_owners": [("P", 30), ("OWN", 70)]}, True, False, id="owner-list"),
    pytest.param({"declared_directors": ["DIR", "P"]}, True, False, id="director-list"),
    pytest.param({}, False, False, id="not-listed"),
]


@pytest.mark.parametrize(("kyc", "in_2025", "in_2026"), DISCLOSURE)
async def test_disclosure_by_kyc_list_in_the_2025_edition(kyc, in_2025, in_2026):
    case = _payee(owners=(("P", 30), ("OWN", 70)), kyc=kyc)

    assert disclosed(await case.run("P", on=ON_2025), "P") is in_2025


@pytest.mark.parametrize(("kyc", "in_2025", "in_2026"), DISCLOSURE)
async def test_disclosure_by_kyc_list_in_the_2026_edition(kyc, in_2025, in_2026):
    case = _payee(owners=(("P", 30), ("OWN", 70)), kyc=kyc)

    assert disclosed(await case.run("P", on=ON_2026), "P") is in_2026


# ---------- O-11, OP-08: a profile dated after the review ----------
@pytest.mark.parametrize(
    ("on", "kyc_as_of", "expected"),
    [
        pytest.param(ON_2025, "2026-04-15", True, id="2025-edition-before-april"),
        pytest.param(ON_2025_LATE, "2026-04-15", False, id="2025-edition-from-april"),
        pytest.param(ON_2025_LATE, "2026-04-01", True, id="2025-edition-dated-the-same-day"),
        pytest.param(ON_2026, "2026-08-10", False, id="2026-edition"),
        pytest.param(ON_2026, "2026-08-09", True, id="2026-edition-dated-the-same-day"),
    ],
)
async def test_disclosure_by_a_profile_dated_after_the_review(on, kyc_as_of, expected):
    case = _payee(run_by=["DIR"], kyc={"kyc_as_of": kyc_as_of, "declared_related_parties": ["X"]})

    assert disclosed(await case.run("X", on=on), "X") is expected


async def test_profile_dated_after_the_review_is_flagged():
    assert "kyc_dated_after_review" in codes(await _payee(kyc={"kyc_as_of": "2026-08-10"}).run("X"))


# ---------- KYC that can't be read ----------
@pytest.mark.parametrize("on", BOTH_EDITIONS)
async def test_unreadable_kyc_leaves_disclosure_unknown(on):
    assert disclosed(await _payee(run_by=["DIR"], kyc=None).run("X", on=on), "X") is None


async def test_unreadable_kyc_is_flagged():
    assert "kyc_unreadable" in codes(await _payee(kyc=None).run("X"))


async def test_unreadable_kyc_gives_no_expected_activity():
    assert (await _payee(kyc=None).run("X")).expected_activity is None


async def test_expected_activity_is_the_text_of_the_profile():
    assert (await _payee().run("X")).expected_activity.text == "Wholesale of garden tools"


async def test_profile_without_expected_activity_is_flagged():
    assert "expected_activity_missing" in codes(await _payee(kyc={"expected_activity": None}).run("X"))


# ---------- B-08: the registry differs from KYC ----------
def _difference(subject_id, relation, kind, kyc_pct=None, registry_pct=None):
    return KycDifference(
        subject_id=subject_id, relation=relation, kind=kind, kyc_pct=kyc_pct, registry_pct=registry_pct
    )


@pytest.mark.parametrize(
    ("kyc", "expected"),
    [
        pytest.param({}, [], id="same"),
        pytest.param(
            {"declared_owners": []}, [_difference("OWN", "owner", "registry_only", None, 100)], id="owner-not-declared"
        ),
        pytest.param(
            {"declared_owners": [("OWN", 60)]}, [_difference("OWN", "owner", "pct_differs", 60, 100)], id="other-share"
        ),
        pytest.param(
            {"declared_owners": [("OWN", 100), ("P", 5)]},
            [_difference("P", "owner", "kyc_only", 5, None)],
            id="owner-not-in-registry",
        ),
        pytest.param({"declared_directors": []}, [_difference("DIR", "director", "registry_only")], id="director"),
        pytest.param(
            {"declared_directors": ["DIR", "P"]}, [_difference("P", "director", "kyc_only")], id="former-director"
        ),
        pytest.param(
            {"declared_related_parties": ["X"]},
            [_difference("X", "related_party", "kyc_only")],
            id="declared-party-the-registry-does-not-link",
        ),
    ],
)
async def test_kyc_differences(kyc, expected):
    assert list((await _payee(kyc=kyc).run("X")).kyc_differences) == expected


async def test_undisclosed_related_party_is_a_kyc_difference():
    findings = await _payee(run_by=["DIR"]).run("X")

    assert list(findings.kyc_differences) == [_difference("X", "related_party", "registry_only")]


async def test_declared_owner_on_the_path_is_not_a_kyc_difference():
    assert (await _payee().run("OWN")).kyc_differences == ()


async def test_registry_that_cannot_be_read_gives_no_kyc_differences():
    case = _payee()
    bank = PatchyBank(case.data(), NotFound("x"), ("get_relationships", "CUST"))

    assert (await case.run("X", bank=bank)).kyc_differences == ()


async def test_missing_registry_share_does_not_establish_a_discrepancy_with_a_declared_owner():
    customer = _payee(owners=(("OWN", None),))

    findings = await customer.run("X")

    assert findings.kyc_differences == ()
