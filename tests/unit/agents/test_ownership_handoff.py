"""Ownership's findings change what Screening searches (BRIEF section 4, plan section 3.3)."""

import datetime as dt

from aml_agent.adapters.fakes import FakeBankGateway, FakeClock, MemoryJournal
from aml_agent.agents import screening_media
from aml_agent.contracts import NotFound, PartyCheck
from aml_agent.graph import CaseGraph
from aml_agent.resilience.screening import ScreeningSession
from tests.unit.agents._ownership_worlds import Case, PatchyBank
from tests.unit.policy._facts import case as facts
from tests.unit.policy._facts import codes, decision, reasons


def _world(holding_owner="BEHIND"):
    """X is 60% held by H, and a listed person has 70% of H: 42% of X, seen only by looking behind H."""
    case = Case()
    case.world.person("Ines Moravec", date_of_birth="1970-01-02", nationality="Austria", entity_id="BEHIND")
    case.world.list_entry("Ines Moravec", date_of_birth="1970-01-02", nationality="Austria")
    case.people("P", "PD")
    case.company("X", [("H", 60), ("P", 40)], ["PD"])
    case.company("H", [(holding_owner, 70), ("P", 30)])
    return case


async def _screen(case, bank=None):
    """Ownership, then the real Screening agent on what it handed over. News needs a model, so it is left out."""
    graph = CaseGraph("ALR-W001")
    bank = bank or FakeBankGateway(case.data())
    owned = await case.run("X", bank=bank, graph=graph)
    asked = [request.model_copy(update={"checks": (PartyCheck.SCREEN,)}) for request in owned.party_requests]
    screened = await screening_media.run(
        asked,
        alert_id="ALR-W001",
        session=ScreeningSession(bank, MemoryJournal(), FakeClock()),
        review_date=dt.date(2026, 8, 9),
        registry=graph.entity_records(),
        owners_by_entity=owned.owners_by_entity,
    )
    return owned, screened, bank


def _facts(owned, screened):
    ownership = {
        "owners_by_entity": owned.owners_by_entity,
        "party_requests": owned.party_requests,
        "flags": owned.flags,
    }
    return facts(path=("CUST", "X"), parties=screened.parties, outcome=screened.outcome, **ownership)


async def test_person_behind_the_holding_company_is_searched():
    _, _, bank = await _screen(_world())

    assert ("Ines Moravec",) in [call.args for call in bank.calls if call.method == "search_screening"]


async def test_person_is_not_searched_when_someone_else_owns_the_holding_company():
    _, _, bank = await _screen(_world(holding_owner="PD"))

    assert ("Ines Moravec",) not in [call.args for call in bank.calls if call.method == "search_screening"]


async def test_screening_result_names_the_holding_company_the_person_was_found_through():
    _, screened, _ = await _screen(_world())

    assert next(p for p in screened.parties if p.entity_id == "BEHIND").found_through == ("X", "H")


async def test_listed_person_behind_the_holding_company_gives_the_reason():
    owned, screened, _ = await _screen(_world())

    assert reasons(_facts(owned, screened)) == {"listed_party_interest"}


async def test_party_ownership_could_not_identify_is_unavailable_and_never_searched():
    case = _world()
    bank = PatchyBank(case.data(), NotFound("x"), ("get_entity", "BEHIND"))

    _, screened, bank = await _screen(case, bank)

    searched = [call.args for call in bank.calls if call.method == "search_screening"]
    found = next(p for p in screened.parties if p.entity_id == "BEHIND")
    assert (found.status.value, ("BEHIND",) in searched) == ("unavailable", False)


async def test_party_ownership_could_not_identify_is_a_failed_check():
    case = _world()
    bank = PatchyBank(case.data(), NotFound("x"), ("get_entity", "BEHIND"))

    owned, screened, _ = await _screen(case, bank)

    assert "party_not_screened" in codes(decision(_facts(owned, screened)).failed_checks)
