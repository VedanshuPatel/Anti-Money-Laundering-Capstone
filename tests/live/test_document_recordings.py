"""Record the two document reads and the activity check using only synthetic inputs."""

from datetime import date
from pathlib import Path

import pytest

from aml_agent.adapters.fakes import FakeBankGateway, FakeModelClient, WorldBuilder
from aml_agent.adapters.model.replay import ReplayModelClient
from aml_agent.agents.documents import FunnelComparison, run
from aml_agent.contracts import ActivityJudgment, CallContext, DocReading, UntrustedText
from aml_agent.prompts.registry import PromptRegistry

ROOT = Path(__file__).resolve().parents[2]
ACCOUNT = "EXT-0018023"
CALLBACK = (
    "Bank callback log dated 2026-08-02. We called the supplier using the number in our bank directory. "
    "Avery Lake, the supplier's treasurer, confirmed collection of INV-8023 into EXT-0018023. "
    "This approval runs from 2026-08-02 through 2026-08-31."
)
EXPECTED_ACTIVITY = "Only one deposit each month from a single customer is expected."


async def _read_documents(client):
    day = date(2026, 8, 12)
    world = WorldBuilder()
    doc_id = world.document(CALLBACK)
    alert_id = world.alert(
        customer_id="C-1", account_id="A-1", triggered=["T-1"], alert_date=day, review_date=day, documents=[doc_id]
    )
    bank = FakeBankGateway(world.build())
    alert = await bank.get_alert(CallContext(alert_id=alert_id, component="documents"), alert_id)
    policy = (ROOT / "data/policies/POL-ALERT-2026.md").read_text(encoding="utf-8")
    excerpt = policy[policy.index("## 4.") : policy.index("## 5.")].strip()
    inputs = {
        "bank": bank,
        "model": client,
        "prompts": PromptRegistry(ROOT / "config/prompts"),
        "credited_account": ACCOUNT,
        "payment_date": day,
        "policy_reference": UntrustedText(text=excerpt, source_id="POL-ALERT-2026"),
    }
    comparison = FunnelComparison(
        credit_count=24,
        sender_count=18,
        counts_met=True,
        outflow_met=True,
        expected_activity=UntrustedText(text=EXPECTED_ACTIVITY, source_id="PROFILE-1"),
    )
    first = await run(alert, **inputs)
    activity = await run(alert, previous=first, comparison=comparison, **inputs)
    return await run(alert, previous=activity, second_read_ids=(doc_id,), **inputs)


async def _record_documents(folder, client):
    recorded = await _read_documents(ReplayModelClient(folder, record_from=client))
    replayed = await _read_documents(ReplayModelClient(folder))
    if recorded != replayed:
        pytest.fail("Document findings changed during replay")
    reading = replayed.documents[0].reading
    if reading is None or replayed.activity_judgment is None:
        pytest.fail("Incomplete document or activity reading")
    return (
        reading.result.value,
        reading.confirmed_by_role.value,
        replayed.activity_judgment.judgment,
        replayed.disagreements,
    )


def _response():
    data = {
        name: {"value": None, "quote": None} for name, field in DocReading.model_fields.items() if field.is_required()
    }
    data.update(
        account_numbers=[{"value": ACCOUNT, "quote": CALLBACK}],
        invoice_numbers=[{"value": "INV-8023", "quote": CALLBACK}],
        confirmed_by_role={"value": "supplier", "quote": CALLBACK},
        result={"value": "confirmed", "quote": CALLBACK},
    )
    return DocReading.model_validate(data)


async def test_replay_all_three_document_prompts_offline(tmp_path):
    answer = _response()
    activity = ActivityJudgment(judgment="inconsistent", quote=EXPECTED_ACTIVITY)
    client = FakeModelClient(
        {"document_facts": [answer], "document_second_read": [answer], "funnel_activity": [activity]}
    )

    result = await _record_documents(tmp_path, client)

    assert result == ("confirmed", "supplier", "inconsistent", ())


@pytest.mark.live
@pytest.mark.slow
async def test_record_document_prompts_on_foundry(recording_model):
    result = await _record_documents(ROOT / "evals/recordings", recording_model)

    assert result == ("confirmed", "supplier", "inconsistent", ())
