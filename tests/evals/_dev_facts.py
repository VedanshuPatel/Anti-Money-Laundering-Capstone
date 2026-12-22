"""Case facts for a dev alert, gathered through the kit's API by the Flow, Ownership and Screening agents.

No document and no article is read, because both need a model: `payee_authority` and `adverse_media` are not checked.
"""

from dataclasses import dataclass

from aml_agent.adapters.fakes import FakeClock, MemoryJournal
from aml_agent.agents import flow, ownership, screening_media
from aml_agent.contracts import (
    AlertDetail,
    CallContext,
    CaseFacts,
    DocumentFindings,
    EditionResult,
    FlowFindings,
    OwnershipFindings,
    PartyCheck,
)
from aml_agent.graph import CaseGraph
from aml_agent.policy import Parameters, check_editions, parameters_in_force
from aml_agent.resilience.screening import ScreeningSession
from tests.unit.policy._config import RULINGS, TABLE


@dataclass(frozen=True)
class DevFindings:
    alert: AlertDetail
    editions: EditionResult
    parameters: Parameters
    graph: CaseGraph
    flow: FlowFindings
    ownership: OwnershipFindings


async def dev_findings(bank, alert_id):
    """What Flow and Ownership find for one alert, on the numbers of the editions in force."""
    ctx, clock, graph = CallContext(alert_id=alert_id, component="eval"), FakeClock(), CaseGraph(alert_id)
    alert = await bank.get_alert(ctx, alert_id)
    policies = [await bank.get_policy(ctx, item.policy_id) for item in (await bank.list_policies(ctx)).policies]
    editions = check_editions(alert.review_date, alert.rule_id, policies, TABLE)
    parameters = parameters_in_force(editions, TABLE, RULINGS)
    traced = await flow.run(alert, flow.FlowParameters.of(parameters), graph, bank=bank, clock=clock)
    numbers = ownership.OwnershipParameters.of(parameters)
    owned = await ownership.run(alert, traced, numbers, graph, bank=bank, clock=clock)
    return DevFindings(alert, editions, parameters, graph, traced, owned)


async def dev_case(bank, alert_id):
    """The facts of one alert, and the parameters of the editions in force."""
    found = await dev_findings(bank, alert_id)
    screened = await screening_media.run(
        [asked.model_copy(update={"checks": (PartyCheck.SCREEN,)}) for asked in found.ownership.party_requests],
        alert_id=alert_id,
        session=ScreeningSession(bank, MemoryJournal(), FakeClock()),
        review_date=found.alert.review_date,
        registry=found.graph.entity_records(),
        rulings=RULINGS.screening,
        owners_by_entity=found.ownership.owners_by_entity,
    )
    documents = DocumentFindings(documents=(), account_found_in=(), activity_judgment=None, disagreements=())
    facts = CaseFacts(
        alert=found.alert,
        editions=found.editions,
        flow=found.flow,
        ownership=found.ownership,
        screening=screened,
        documents=documents,
    )
    return facts, found.parameters
