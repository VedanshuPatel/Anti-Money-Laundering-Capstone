"""Local registry data and port fakes for screening scenarios."""

from aml_agent.adapters.fakes import FakeBankGateway, FakeClock, MemoryJournal
from aml_agent.contracts import Company, PartyRequest, Person


def person(key, name, birth="1982-05-16", nation="Ireland", city="Dublin"):
    return Person.model_validate(
        {"entity_id": key, "name": name, "type": "person", "date_of_birth": birth, "nationality": nation, "city": city}
    )


def company(key, name, registration="E-30", region="Ireland"):
    return Company.model_validate(
        {"entity_id": key, "name": name, "type": "company", "registration_id": registration, "jurisdiction": region}
    )


def party(entity, *, through=(), checks=("screen",), role="owner"):
    return PartyRequest.model_validate(
        {
            "entity_id": entity.entity_id,
            "name": entity.name,
            "name_forms": [],
            "role": [role],
            "checks": checks,
            "found_through": through,
        }
    )


async def exercise(world, requests, entities, *, bank=None, journal=None, **options):
    from aml_agent.agents.screening_media import ScreeningParameters, ScreeningSession, run

    session = ScreeningSession(bank or FakeBankGateway(world.build()), journal or MemoryJournal(), FakeClock())
    parameters = options.pop("parameters", ScreeningParameters("POL-SCREEN-2026", max_attempts=3))
    return await run(
        requests,
        alert_id="A",
        session=session,
        parameters=parameters,
        registry={e.entity_id: e for e in entities},
        **options,
    )
