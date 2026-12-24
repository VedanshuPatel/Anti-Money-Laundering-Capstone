"""Alert-level behaviour of the screening and media agent."""

from datetime import date

import pytest

from aml_agent.adapters.fakes import WorldBuilder
from aml_agent.contracts import ScreeningResult
from tests.unit.agents._screening import company, exercise, party, person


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
        bank.fail_next("search_screening", ScreeningNotSent(), times=3)
    return world, bank


@pytest.mark.parametrize("review_date", ["2025-01-01", "2025-12-31", "2026-01-01", "2026-07-01"])
async def test_run_applies_2026_screening_to_every_in_scope_review(review_date):
    payee = company("C", "Ocean Freight Ltd")
    owner = person("P", "Rana Holm")
    world = WorldBuilder()
    world.list_entry(payee.name.text, kind="company", registration_id="Z-99", jurisdiction="France")
    requests = [party(payee, role="path_entity"), party(owner, through=("C",))]

    result = await exercise(world, requests, [payee, owner], review_date=date.fromisoformat(review_date))

    assert [(p.entity_id, p.status) for p in result.parties] == [("C", "possible_match_discounted"), ("P", "clear")]


@pytest.mark.parametrize("review_date", ["2024-01-15", "2024-06-01", "2024-12-31"])
async def test_run_stops_out_of_range_reviews_before_any_search(review_date):
    from aml_agent.adapters.fakes import FakeBankGateway, MemoryJournal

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
    )

    assert (result, bank.calls, [(key, kind) for key, kind, _ in journal.exceptions]) == (
        None,
        [],
        [("A", "review_date_out_of_range")],
    )


@pytest.mark.parametrize("region", ["United States", "Ireland"], ids=["P-02-us", "P-02-foreign"])
async def test_2025_owner_is_identified_after_two_timeouts_in_either_jurisdiction(region):
    payee = company("C", "Ocean Freight Ltd", region=region)
    owner = person("P", "Rana Holm")
    world = WorldBuilder()
    world.list_entry(owner.name.text, date_of_birth=owner.date_of_birth, nationality=owner.nationality)
    world.fault(owner.name.text, failures=2)
    requests = [party(payee, role="path_entity"), party(owner, through=("C",))]

    result = await exercise(world, requests, [payee, owner], review_date=date(2025, 6, 30))

    assert [(p.entity_id, p.status, len(p.attempts)) for p in result.parties] == [
        ("C", "clear", 1),
        ("P", "confirmed_match", 3),
    ]


@pytest.mark.parametrize(
    ("candidate", "nationality", "outcome", "notes"),
    [
        pytest.param(
            "Alex Blooms",
            "United States",
            "possible_match_discounted",
            [("P", "screening_person_name_differs")],
            id="OP-12-near-name",
        ),
        pytest.param("Alex Bloom", "United States", "confirmed_match", [], id="OP-12-at-threshold"),
        pytest.param("Alex Bloom", "Canada", "possible_match_discounted", [], id="OP-12-nationality-also-differs"),
        pytest.param("Alix Bloom", "United States", "confirmed_match", [], id="OP-12-exact-name"),
    ],
)
async def test_run_notes_a_person_name_difference_when_both_other_identifiers_agree(
    candidate, nationality, outcome, notes
):
    subject = person("P", "Alix Bloom", birth="1989-09-02", nation="United States")
    world = WorldBuilder()
    world.list_entry(candidate, date_of_birth=subject.date_of_birth, nationality=nationality)

    result = await exercise(world, [party(subject)], [subject])

    assert (result.outcome, [(f.subject_id, f.code) for f in result.flags]) == (outcome, notes)


@pytest.mark.parametrize(
    ("registration", "region", "agreement", "difference"),
    [
        pytest.param("TX-67890", "United States (Texas)", "jurisdiction", "registration_id", id="S-06-registration"),
        pytest.param("TX-12345", "United States (Ohio)", "registration_id", "jurisdiction", id="OP-16-jurisdiction"),
    ],
)
async def test_run_keeps_the_company_match_and_identifies_the_conflict_for_the_note(
    registration, region, agreement, difference
):
    target = company("C", "ABC Trading LLC", registration="TX-12345", region="United States (Texas)")
    world = WorldBuilder()
    world.list_entry(target.name.text, kind="company", registration_id=registration, jurisdiction=region)
    request = party(target, role="path_entity")

    result = await exercise(world, [request], [target])

    assert (
        result.outcome,
        result.parties[0].hits[0].identifiers,
        [(flag.subject_id, flag.code) for flag in result.flags],
    ) == (
        "confirmed_match",
        {"name": "agree", agreement: "agree", difference: "differ"},
        [("C", "screening_company_identifier_conflict")],
    )


@pytest.mark.parametrize(
    ("registration", "region", "expected"),
    [
        ("TX-2", "Texas", ("C matched E on company name and jurisdiction. The registration numbers differ.",)),
        ("TX-1", "Ohio", ("C matched E on company name and registration number. The jurisdictions differ.",)),
        ("TX-1", "Texas", ()),
        (None, "Texas", ()),
        ("TX-2", "Ohio", ()),
    ],
)
async def test_company_conflict_notes_explain_only_conflicting_matches(registration, region, expected):
    from aml_agent.agents.screening_hits import company_conflict_notes
    from aml_agent.contracts import ScreeningFindings

    target = company("C", "ABC Trading LLC", registration="TX-1", region="Texas")
    world = WorldBuilder()
    world.list_entry(target.name.text, kind="company", registration_id=registration, jurisdiction=region, entry_id="E")
    findings = await exercise(world, [party(target, role="path_entity")], [target])
    saved = ScreeningFindings.model_validate_json(findings.model_dump_json())

    notes = company_conflict_notes(saved)

    assert notes == expected


# ---------- Screening handoff ----------
async def test_screening_refuses_an_attempt_budget_from_another_procedure():
    from aml_agent.agents.screening_media import ScreeningParameters
    from aml_agent.contracts import ConfigInvalid

    parameters = ScreeningParameters("POL-SCREEN-2026", 2)

    with pytest.raises(ConfigInvalid, match="three attempts"):
        await exercise(WorldBuilder(), [], [], parameters=parameters)


async def test_screening_accepts_a_newer_screening_edition_and_attempt_budget():
    from aml_agent.agents.screening_media import ScreeningParameters

    subject = company("C", "Harbour Metals Ltd")
    world = WorldBuilder()
    world.fault(subject.name.text, failures=3)
    parameters = ScreeningParameters("POL-SCREEN-2027", 4)

    result = await exercise(world, [party(subject, role="path_entity")], [subject], parameters=parameters)

    assert ([(p.status, len(p.attempts)) for p in result.parties] if result is not None else None) == [("clear", 4)]


async def test_screening_requires_original_findings_before_a_second_read():
    from aml_agent.contracts import GuardrailViolation

    with pytest.raises(GuardrailViolation, match="original screening"):
        await exercise(WorldBuilder(), [], [], second_read_ids=("N",))


async def test_screening_with_saved_findings_requires_no_second_search():
    world, requests, entities = _scenario("confirmed")
    original = await exercise(world, requests, entities)

    resumed = await exercise(WorldBuilder(), requests, entities, previous=original)

    assert resumed == original


async def test_screening_requires_a_reader_to_revisit_saved_articles():
    from aml_agent.contracts import ConfigInvalid

    previous = await exercise(WorldBuilder(), [], [])

    with pytest.raises(ConfigInvalid, match="article reader"):
        await exercise(WorldBuilder(), [], [], previous=previous, second_read_ids=("N",))


async def test_screening_does_not_silently_skip_a_requested_media_check():
    from aml_agent.contracts import ConfigInvalid

    subject = person("P", "Mira Holt")
    request = party(subject, checks=("media",))

    with pytest.raises(ConfigInvalid, match="article reader"):
        await exercise(WorldBuilder(), [request], [subject])


async def test_screening_keeps_the_best_score_when_the_same_entry_matches_an_alternate_spelling():
    subject = person("P", "Mira Holt")
    world = WorldBuilder()
    world.list_entry(subject.name.text, date_of_birth=subject.date_of_birth, nationality=subject.nationality)
    spelling = subject.name.model_copy(update={"text": "Mira Holte"})
    request = party(subject).model_copy(update={"name_forms": (spelling,)})

    result = await exercise(world, [request], [subject])

    assert [hit.score for hit in result.parties[0].hits] == [1.0]


async def test_screening_unresolved_person_is_flagged_when_the_list_omits_birth_date():
    subject = person("P", "Mira Holt")
    world = WorldBuilder()
    world.list_entry(subject.name.text, nationality=subject.nationality)

    result = await exercise(world, [party(subject)], [subject])

    assert ("screening_unresolved", "P") in [(item.code, item.subject_id) for item in result.flags]


async def test_screening_partial_response_with_invalid_hit_cannot_be_clear():
    from aml_agent.adapters.fakes import FakeBankGateway

    subject = person("P", "Mira Holt")
    world = WorldBuilder()
    world.list_entry(subject.name.text)
    data = world.build()
    del data["screening_list"][0]["entry_id"]

    result = await exercise(world, [party(subject)], [subject], bank=FakeBankGateway(data))

    assert (result.outcome, [flag.code for flag in result.flags]) == ("unavailable", ["screening_invalid"])
