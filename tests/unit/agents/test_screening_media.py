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


@pytest.mark.parametrize(
    ("name", "fault", "status", "flag"),
    [
        pytest.param("3M", None, "unavailable", "screening_unsearchable", id="S-12-too-short"),
        pytest.param("東京銀行", None, "unavailable", "screening_unsearchable", id="S-11-no-comparable-letters"),
        pytest.param("Vale Ltd", "missing", "unavailable", "screening_registry_missing", id="missing-record"),
        pytest.param("Vale Ltd", "invalid", "unavailable", "screening_invalid", id="invalid-response"),
        pytest.param("Vale Ltd", "unsent", "unavailable", "screening_not_sent", id="OP-48-unsent"),
        pytest.param(
            "Vale Ltd",
            "no-id",
            "possible_match_discounted",
            "screening_company_list_identifiers_missing",
            id="OP-09-no-id",
        ),
    ],
)
async def test_run_flags_incomplete_checks(name, fault, status, flag):
    from tests.unit.agents._screening import company

    entity = company("C", name)
    world, bank = _incomplete_bank(name, fault)
    registry = () if fault == "missing" else (entity,)

    result = await exercise(world, (party(entity),), registry, bank=bank)

    assert (result.outcome, [(f.subject_id, f.code) for f in result.flags]) == (status, [("C", flag)])


def _incomplete_bank(name, fault):
    from aml_agent.adapters.fakes import FakeBankGateway
    from aml_agent.contracts import RecordInvalid, ScreeningNotSent

    world = WorldBuilder()
    if fault == "no-id":
        world.list_entry(name, kind="company")
    bank = FakeBankGateway(world.build())
    if fault == "invalid":
        bank.fail_next("search_screening", RecordInvalid("ScreeningSearch", None, ("hits",)))
    if fault == "unsent":
        bank.fail_next("search_screening", ScreeningNotSent())
    return world, bank


@pytest.mark.parametrize(
    ("candidate", "failures", "expected"),
    [
        pytest.param("abcdefghij", 0, "confirmed_match", id="above-cutoff"),
        pytest.param("abcdefghiX", 0, "possible_match_discounted", id="exactly-0.9"),
        pytest.param("abcdefghij", "always", "unavailable", id="one-retry"),
        pytest.param("unrelated", 0, "clear", id="no-hit"),
    ],
)
async def test_run_legacy_edition_checks_only_payee_by_score(candidate, failures, expected):
    from datetime import date

    from aml_agent.agents.screening_media import ScreeningParameters
    from tests.unit.agents._screening import company

    payee = company("C", "abcdefghij")
    other = person("P", "Gemma North")
    world = WorldBuilder()
    world.list_entry(candidate, kind="company")
    world.fault(payee.name.text, failures=failures)
    requests = (party(other), party(payee, checks=("screen", "media"), role="path_entity"))

    result = await exercise(
        world,
        requests,
        (other, payee),
        direct_payee_id="C",
        review_date=date(2025, 6, 1),
        parameters=ScreeningParameters("POL-SCREEN-2024", max_attempts=2, score_above=0.9),
    )

    assert [(p.entity_id, p.status) for p in result.parties] == [("C", expected)]


@pytest.mark.parametrize(
    ("review_date", "expected"),
    [
        pytest.param("2025-01-01", [("C", "confirmed_match")], id="first-2025-review"),
        pytest.param("2025-12-31", [("C", "confirmed_match")], id="last-2025-review"),
        pytest.param("2026-01-01", [("C", "possible_match_discounted"), ("P", "clear")], id="first-2026-review"),
    ],
)
async def test_run_selects_screening_from_review_date(review_date, expected):
    from datetime import date

    from tests.unit.agents._screening import company

    payee = company("C", "Ocean Freight Ltd")
    owner = person("P", "Rana Holm")
    world = WorldBuilder()
    world.list_entry(payee.name.text, kind="company", registration_id="Z-99", jurisdiction="France")
    requests = [party(payee, role="path_entity"), party(owner)]

    result = await exercise(
        world, requests, [payee, owner], review_date=date.fromisoformat(review_date), direct_payee_id="C"
    )

    assert [(p.entity_id, p.status) for p in result.parties] == expected


@pytest.mark.parametrize(
    ("review_date", "supplied"),
    [
        ("2025-12-31", ("POL-SCREEN-2026", 3)),
        ("2026-01-01", ("POL-SCREEN-2024", 2, 0.9)),
    ],
)
async def test_run_rejects_an_edition_inconsistent_with_review_date(review_date, supplied):
    from datetime import date

    from aml_agent.agents.screening_media import ScreeningParameters
    from aml_agent.contracts import ConfigInvalid
    from tests.unit.agents._screening import company

    payee = company("C", "Ocean Freight Ltd")
    parameters = ScreeningParameters(*supplied)
    request = party(payee, role="path_entity")

    with pytest.raises(ConfigInvalid, match="review date"):
        await exercise(
            WorldBuilder(),
            [request],
            [payee],
            review_date=date.fromisoformat(review_date),
            parameters=parameters,
            direct_payee_id="C",
        )


@pytest.mark.parametrize("review_date", ["2024-01-15", "2024-06-01", "2024-12-31"])
async def test_run_stops_out_of_range_reviews_before_any_search(review_date):
    from datetime import date

    from aml_agent.adapters.fakes import FakeBankGateway, MemoryJournal
    from tests.unit.agents._screening import company

    payee = company("C", "Ocean Freight Ltd")
    world = WorldBuilder()
    bank = FakeBankGateway(world.build())
    journal = MemoryJournal()
    request = party(payee, role="path_entity", checks=("screen", "media"))

    result = await exercise(
        world,
        [request],
        [payee],
        bank=bank,
        journal=journal,
        review_date=date.fromisoformat(review_date),
        direct_payee_id="C",
    )

    assert (result, bank.calls, [(key, kind) for key, kind, _ in journal.exceptions]) == (
        None,
        [],
        [("A", "review_date_out_of_range")],
    )
