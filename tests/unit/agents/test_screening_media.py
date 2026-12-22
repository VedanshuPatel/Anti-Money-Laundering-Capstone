"""Alert-level behaviour of the screening and media agent."""

import pytest

from aml_agent.adapters.fakes import WorldBuilder
from aml_agent.contracts import ScreeningResult
from tests.unit.agents._screening import exercise, party, person


@pytest.mark.parametrize(
    ("mode", "outcome"),
    [
        pytest.param("no_hits", ScreeningResult.CLEAR, id="all-clear"),
        pytest.param("different", ScreeningResult.POSSIBLE_MATCH_DISCOUNTED, id="discounted"),
        pytest.param("confirmed", ScreeningResult.CONFIRMED_MATCH, id="confirmed"),
        pytest.param("outage", ScreeningResult.UNAVAILABLE, id="S-01"),
        pytest.param("mixed", ScreeningResult.UNAVAILABLE, id="S-09"),
    ],
)
async def test_run_applies_screening_precedence(mode, outcome):
    world, requests, registry = _scenario(mode)

    findings = await exercise(world, requests, registry)

    assert findings.outcome == outcome


def _scenario(mode):
    world = WorldBuilder()
    owner = person("P", "Mira Holt")
    other = person("Q", "Bryce Snow")
    if mode in {"confirmed", "mixed", "different"}:
        nation = "Canada" if mode == "different" else owner.nationality
        world.list_entry(owner.name.text, date_of_birth=owner.date_of_birth, nationality=nation)
    if mode in {"outage", "mixed"}:
        world.fault(other.name.text, failures="always")
    return world, (party(owner, through=("H",)), party(other)), (owner, other)


async def test_run_retains_indirect_listed_ownership_during_an_outage():
    from aml_agent.contracts import EffectiveOwner

    world, requests, registry = _scenario("mixed")
    owners = {"C": (EffectiveOwner(owner_id="P", pct=35, chains=(("C", "H", "P"),), sources=()),)}

    findings = await exercise(world, requests, registry, owners_by_entity=owners)

    assert (findings.parties[0].found_through, findings.listed_ownership_by_entity) == (("H",), {"C": 35})


async def test_run_shares_each_name_search_but_resolves_each_person_separately():
    from aml_agent.adapters.fakes import FakeBankGateway

    world = WorldBuilder()
    world.list_entry("Rene Bernal", date_of_birth="1982-05-16", nationality="Ireland")
    first = person("P", "René Bernal")
    second = person("Q", "René Bernal", birth="2000-03-04")
    bank = FakeBankGateway(world.build())

    findings = await exercise(world, (party(first), party(second)), (first, second), bank=bank)

    assert ([c.args[0] for c in bank.calls], [(p.entity_id, p.status, len(p.hits)) for p in findings.parties]) == (
        ["René Bernal", "Rene Bernal"],
        [("P", "confirmed_match", 1), ("Q", "possible_match_discounted", 1)],
    )
