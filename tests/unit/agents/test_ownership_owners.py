"""Effective owners, beneficial owners and the parties to check (plan sections 6.2, 6.3; O-01 to O-05, O-10, T-10)."""

import pytest

from aml_agent.adapters.fakes import FakeBankGateway
from aml_agent.contracts import NotFound, RecordInvalid, ServiceUnavailable
from aml_agent.graph import CaseGraph
from tests.unit.agents._ownership_worlds import Case, PatchyBank, codes, requests

FIVE = ("P1", "P2", "P3", "P4", "P5")


def _payee(owners, directors=("PD",), people=("P", "Q", "PD")):
    case = Case()
    case.people(*people)
    case.company("X", owners, directors)
    return case


def _held_through(share_of_holding, people=("P", "Q", "PD")):
    """P has `share_of_holding` percent of H, which has half of X."""
    case = _payee([("H", 50), ("Q", 50)], people=people)
    case.company("H", [("P", share_of_holding), ("Q", 100 - share_of_holding)], ["HD"])
    return case


# ---------- effective and beneficial owners ----------
async def test_effective_owner_share_is_the_sum_over_every_chain():
    case = _payee([("H", 50), ("P", 10), ("Q", 40)])
    case.company("H", [("P", 60), ("Q", 40)])

    findings = await case.run("X")

    assert {owner.owner_id: owner.pct for owner in findings.owners_by_entity["X"]} == {"P": 40, "Q": 60}


async def test_owners_by_entity_covers_the_customer_and_every_path_company():
    case = _payee([("P", 100)])
    case.company("Y", [("Q", 100)])

    assert set((await case.run("X", "Y")).owners_by_entity) == {"CUST", "X", "Y"}


@pytest.mark.parametrize(
    ("pct", "expected"),
    [pytest.param(25.00, ("Q", "P"), id="25.00"), pytest.param(24.99, ("Q",), id="24.99")],
)
async def test_beneficial_owner_starts_at_exactly_25_percent(pct, expected):
    findings = await _payee([("P", pct), ("Q", 100 - pct)]).run("X")

    assert findings.beneficial_owners == expected


async def test_beneficial_owner_through_split_chains_of_exactly_25_percent():
    case = _payee([("H", 12.5), ("K", 12.5), ("Q", 75)])
    case.company("H", [("P", 100)])
    case.company("K", [("P", 100)])

    assert "P" in (await case.run("X")).beneficial_owners


async def test_beneficial_owners_five_at_20_percent_gives_none():
    findings = await _payee([(p, 20) for p in FIVE], people=(*FIVE, "PD")).run("X")

    assert findings.beneficial_owners == ()


async def test_beneficial_owners_are_those_of_the_last_holder():
    case = _payee([("P", 100)])
    case.company("Y", [("Q", 100)])

    assert (await case.run("X", "Y")).beneficial_owners == ("Q",)


async def test_beneficial_owners_when_a_person_holds_the_last_account_are_none():
    case = _payee([("P", 100)])

    assert (await case.run("X", "Q")).beneficial_owners == ()


async def test_circular_ownership_ends_and_is_flagged():
    case = _payee([("H", 20), ("P", 80)])
    case.company("H", [("X", 20), ("Q", 80)])

    findings = await case.run("X")

    assert (findings.beneficial_owners, "circular_ownership" in codes(findings)) == (("P",), True)


# ---------- O-05: percentages that don't add up, or are missing ----------
async def test_owner_shares_that_do_not_sum_to_100_are_flagged():
    assert "owner_shares_not_100" in codes(await _payee([("P", 60)]).run("X"))


async def test_owner_with_no_stated_share_is_screened():
    findings = await _payee([("P", None), ("Q", 60)]).run("X")

    assert [check.value for check in requests(findings)["P"].checks] == ["screen", "media"]


async def test_owner_with_no_stated_share_is_flagged():
    assert "owner_share_missing" in codes(await _payee([("P", None), ("Q", 60)]).run("X"))


async def test_owner_with_no_stated_share_is_not_given_one():
    findings = await _payee([("P", None), ("Q", 60)]).run("X")

    assert [owner.owner_id for owner in findings.owners_by_entity["X"]] == ["Q"]


# ---------- the parties to check ----------
async def test_person_behind_a_holding_company_is_requested_through_it():
    findings = await _held_through(20).run("X")

    assert requests(findings)["P"].found_through == ("X", "H")


async def test_holding_company_itself_is_not_requested():
    assert "H" not in requests(await _held_through(20).run("X"))


@pytest.mark.parametrize(
    ("of_holding", "checks"),
    [
        pytest.param(20, ["screen"], id="10-percent"),
        pytest.param(50, ["screen", "media"], id="25-percent"),
        pytest.param(49.98, ["screen"], id="24.99-percent"),
    ],
)
async def test_owner_checks_follow_the_effective_share(of_holding, checks):
    findings = await _held_through(of_holding).run("X")

    assert [check.value for check in requests(findings)["P"].checks] == checks


async def test_owner_below_10_percent_is_not_requested():
    assert "P" not in requests(await _held_through(19.98).run("X"))


async def test_every_director_of_every_path_entity_is_requested():
    case = _payee([("P", 100)], directors=["PD", "D2"], people=("P", "Q", "PD", "D2", "YD"))
    case.company("Y", [("Q", 100)], ["YD"])

    findings = await case.run("X", "Y")

    assert {key: asked.found_through for key, asked in requests(findings).items() if "director" in asked.role} == {
        "PD": ("X",),
        "D2": ("X",),
        "YD": ("Y",),
    }


async def test_company_director_is_requested_by_name():
    case = _payee([("P", 100)], directors=["BOARD"])
    case.company("BOARD")

    assert requests(await case.run("X"))["BOARD"].name.text == "BOARD Ltd"


async def test_customer_and_its_own_people_are_not_requested():
    findings = await _payee([("P", 100)]).run("X", "CUST")

    assert set(requests(findings)) == {"X", "P", "PD"}


async def test_party_with_two_roles_is_requested_once_with_both():
    findings = await _payee([("P", 100)], directors=["P"]).run("X")

    assert [role.value for role in requests(findings)["P"].role] == ["director", "owner"]


async def test_person_holding_a_path_account_is_requested():
    assert [role.value for role in requests(await _payee([("P", 100)]).run("Q", "X"))["Q"].role] == ["path_entity"]


# ---------- records that can't be read ----------
UNREADABLE = [
    pytest.param(NotFound("x"), id="not-found"),
    pytest.param(ServiceUnavailable("x"), id="unavailable"),
    pytest.param(RecordInvalid("Person", "P", ("name",)), id="invalid"),
]


@pytest.mark.parametrize("error", UNREADABLE)
@pytest.mark.parametrize("party", ["X", "P", "PD"])
async def test_party_that_cannot_be_identified_is_still_requested(party, error):
    case = _payee([("P", 100)])
    bank = PatchyBank(case.data(), error, ("get_entity", party))

    assert party in requests(await case.run("X", bank=bank))


async def test_party_that_cannot_be_identified_is_flagged():
    case = _payee([("P", 100)])
    bank = PatchyBank(case.data(), NotFound("x"), ("get_entity", "P"))

    assert ("entity_unreadable", "P") in [(f.code, f.subject_id) for f in (await case.run("X", bank=bank)).flags]


async def test_relationships_that_cannot_be_read_are_flagged():
    case = _payee([("P", 100)])
    bank = PatchyBank(case.data(), NotFound("x"), ("get_relationships", "X"))

    assert "relationships_unreadable" in codes(await case.run("X", bank=bank))


# ---------- reading ----------
async def test_each_record_is_read_once():
    case = _held_through(20)
    bank = FakeBankGateway(case.data())

    await case.run("X", "H", bank=bank)

    asked = [(call.method, call.args) for call in bank.calls]
    assert len(asked) == len(set(asked))


async def test_a_resumed_alert_reads_nothing_again():
    case = _held_through(20, people=("P", "Q", "PD", "HD"))
    graph = CaseGraph("ALR-W001")
    first = await case.run("X", graph=graph)
    bank = FakeBankGateway(case.data())

    resumed = await case.run("X", bank=bank, graph=CaseGraph.restore("ALR-W001", graph.snapshot()))

    assert (resumed, bank.calls) == (first, [])


async def test_as_of_dates_name_every_record_read():
    findings = await _payee([("P", 100)]).run("X")

    assert {(s.system.value, s.record_id) for s in findings.as_of_dates} == {
        ("kyc", "CUST"),
        *(("registry", key) for key in ("CUST", "OWN", "X", "P", "PD")),
    }
