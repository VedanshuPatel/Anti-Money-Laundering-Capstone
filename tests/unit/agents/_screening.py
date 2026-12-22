"""Local registry data and port fakes for screening scenarios."""

from datetime import date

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


async def exercise(world, requests, entities, *, bank=None, journal=None, review_date=date(2026, 6, 1), **options):
    from aml_agent.agents.screening_media import ScreeningSession, run

    session = ScreeningSession(bank or FakeBankGateway(world.build()), journal or MemoryJournal(), FakeClock())
    return await run(
        requests,
        alert_id="A",
        session=session,
        review_date=review_date,
        registry={e.entity_id: e for e in entities},
        **options,
    )
