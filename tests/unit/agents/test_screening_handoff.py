"""Policy reasons for incomplete searches, including recovery within the same alert."""

import pytest

from aml_agent.adapters.fakes import FakeBankGateway, FakeClock, MemoryJournal, WorldBuilder
from aml_agent.contracts import Attempt, RecordInvalid, ScreeningNotSent, ScreeningTimeout
from tests.unit.agents._screening import company, exercise, party, person
from tests.unit.policy._facts import case, decision, reasons, shown


def _policy_reasons(findings, request):
    return reasons(case(parties=findings.parties, outcome=findings.outcome, party_requests=[request]))


async def test_director_match_survives_an_outage_on_the_accented_spelling():
    director = person("D", "René Bernal")
    request = party(director, role="director", through=("X",))
    world = WorldBuilder()
    world.list_entry("Rene Bernal", date_of_birth=director.date_of_birth, nationality=director.nationality)
    world.fault(director.name.text, failures="always")

    findings = await exercise(world, [request], [director])

    assert _policy_reasons(findings, request) == {"screening_unavailable", "listed_party_interest"}


async def test_restarted_search_keeps_the_final_attempt_when_the_result_was_not_saved():
    entity = company("X", "Vale Ltd")
    request = party(entity)
    world, journal = WorldBuilder(), MemoryJournal()
    key = world.fault(entity.name.text, failures="always")
    for n in (1, 2):
        await journal.record_screening_attempt("A", key, n)
        timeout = Attempt(n=n, name_key=key, http_status=503, search_id=None, at=FakeClock().now())
        await journal.save_screening_result("A", timeout, None)
    await journal.record_screening_attempt("A", key, 3)

    resumed = await exercise(world, [request], [entity], journal=journal)
    result = decision(case(party_requests=[request]).model_copy(update={"screening": resumed}))

    unavailable = next(v for v in result.verdicts if v.code == "screening_unavailable")
    assert (result.reasons, unavailable.inputs["attempts"], result.failed_checks) == (("screening_unavailable",), 3, ())


async def test_retry_after_exhaustion_preserves_the_outage_verdict():
    entity = company("X", "Vale Ltd")
    request = party(entity)
    world, journal = WorldBuilder(), MemoryJournal()
    world.fault(entity.name.text, failures="always")
    await exercise(world, [request], [entity], journal=journal)

    resumed = await exercise(world, [request], [entity], journal=journal)

    assert _policy_reasons(resumed, request) == {"screening_unavailable"}


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(ScreeningNotSent, id="no-connection"),
        pytest.param(lambda: RecordInvalid("ScreeningSearch", None, ("hits",)), id="unreadable-answer"),
    ],
)
async def test_incomplete_search_without_exhaustion_is_not_shown_as_an_outage(error):
    entity = company("X", "Vale Ltd")
    request = party(entity)
    world = WorldBuilder()
    bank = FakeBankGateway(world.build())
    bank.fail_next("search_screening", ScreeningTimeout(), times=2)
    bank.fail_next("search_screening", error(), times=3 if error is ScreeningNotSent else 1)

    findings = await exercise(world, [request], [entity], bank=bank)
    facts = case(parties=findings.parties, outcome=findings.outcome, party_requests=[request])

    assert shown(facts) == set()
