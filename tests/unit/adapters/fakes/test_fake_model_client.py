"""The model fake answers with what a test supplies, in order, and fails the way the real client does."""

import pytest

from aml_agent.adapters.fakes import FakeModelClient
from aml_agent.contracts import ActivityJudgment, ModelInvalidOutput, ModelRefused, PolicyReview, RecordingMissing
from tests.contract.suites.samples import ACTIVITY, activity_call

UNCLEAR = ActivityJudgment(judgment="unclear", quote="Freight receipts")


async def test_fake_model_gives_supplied_answers_in_order():
    client = FakeModelClient({"funnel_activity": [ACTIVITY, UNCLEAR]})
    await client.complete(activity_call())

    result = await client.complete(activity_call())

    assert result.parsed == UNCLEAR


async def test_fake_model_raises_a_supplied_error():
    client = FakeModelClient({"funnel_activity": [ModelRefused("declined")]})

    with pytest.raises(ModelRefused):
        await client.complete(activity_call())


async def test_fake_model_passes_the_call_to_a_supplied_function():
    client = FakeModelClient(
        {"funnel_activity": [lambda call: ACTIVITY.model_copy(update={"quote": call.prompt.version})]}
    )

    result = await client.complete(activity_call())

    assert result.parsed.quote == "1"


async def test_fake_model_with_no_answer_left_raises_recording_missing():
    client = FakeModelClient({"funnel_activity": [ACTIVITY]})
    await client.complete(activity_call())

    with pytest.raises(RecordingMissing):
        await client.complete(activity_call())


async def test_fake_model_with_no_answer_for_the_prompt_raises_recording_missing():
    with pytest.raises(RecordingMissing):
        await FakeModelClient({}).complete(activity_call())


async def test_fake_model_answer_of_the_wrong_model_raises_invalid_output():
    client = FakeModelClient({"funnel_activity": [PolicyReview(checks=(), gaps=())]})

    with pytest.raises(ModelInvalidOutput):
        await client.complete(activity_call())


async def test_fake_model_records_each_call():
    client = FakeModelClient({"funnel_activity": [ACTIVITY]})

    await client.complete(activity_call())

    assert client.calls == [activity_call()]


async def test_fake_model_result_is_not_marked_replayed():
    assert (await FakeModelClient({"funnel_activity": [ACTIVITY]}).complete(activity_call())).replayed is False
