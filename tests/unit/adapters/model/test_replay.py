"""Record and replay of model calls (ADR 0006)."""

import json

import pytest

from aml_agent.adapters.fakes import FakeModelClient
from aml_agent.adapters.model.replay import ReplayModelClient, recording_key
from aml_agent.contracts import ModelCallContext, ModelRefused, RecordingMissing, UntrustedText
from tests.contract.suites.samples import ACTIVITY, activity_call


async def _record(folder, call=None):
    wrapped = FakeModelClient({"funnel_activity": [ACTIVITY]})
    return await ReplayModelClient(folder, record_from=wrapped).complete(call or activity_call())


def _files(folder):
    return [path for path in folder.rglob("*") if path.is_file()]


def _with_prompt(**changes):
    call = activity_call()
    return call.model_copy(update={"prompt": call.prompt.model_copy(update=changes)})


def _with_text(text):
    call = activity_call()
    block = call.data[0].model_copy(update={"content": UntrustedText(text=text, source_id="ENT-1")})
    return call.model_copy(update={"data": (block,)})


async def test_replay_identical_call_is_answered_from_its_recording(tmp_path):
    await _record(tmp_path)

    result = await ReplayModelClient(tmp_path).complete(activity_call())

    assert (result.parsed, result.replayed) == (ACTIVITY, True)


async def test_replay_names_the_model_that_first_answered(tmp_path):
    await _record(tmp_path)

    result = await ReplayModelClient(tmp_path).complete(activity_call())

    assert (result.provider, result.model) == ("fake", "fake")


async def test_replay_with_no_recording_says_so(tmp_path):
    with pytest.raises(RecordingMissing):
        await ReplayModelClient(tmp_path).complete(activity_call())


async def test_replay_changed_prompt_hash_has_no_recording(tmp_path):
    await _record(tmp_path)

    with pytest.raises(RecordingMissing):
        await ReplayModelClient(tmp_path).complete(_with_prompt(prompt_hash="1" * 64))


async def test_replay_changed_input_has_no_recording(tmp_path):
    await _record(tmp_path)

    with pytest.raises(RecordingMissing):
        await ReplayModelClient(tmp_path).complete(_with_text("Other text"))


def test_recording_key_does_not_depend_on_the_alert_or_step():
    call = activity_call()
    elsewhere = call.model_copy(update={"context": ModelCallContext(alert_id="ALR-W009", step="x", agent="y")})

    assert recording_key(elsewhere) == recording_key(call)


async def test_recording_returns_the_live_answer_unchanged(tmp_path):
    result = await _record(tmp_path)

    assert (result.parsed, result.replayed) == (ACTIVITY, False)


async def test_recording_holds_only_the_key_the_answer_the_tokens_and_the_model(tmp_path):
    await _record(tmp_path)

    recording = json.loads(_files(tmp_path)[0].read_text(encoding="utf-8"))

    assert sorted(recording) == ["key", "model", "parsed", "provider", "usage"]


async def test_recording_a_call_again_replaces_its_recording(tmp_path):
    await _record(tmp_path)

    await _record(tmp_path)

    assert len(_files(tmp_path)) == 1


async def test_recording_a_failed_read_saves_nothing(tmp_path):
    client = ReplayModelClient(tmp_path, record_from=FakeModelClient({"funnel_activity": [ModelRefused("refusal")]}))

    with pytest.raises(ModelRefused):
        await client.complete(activity_call())

    assert _files(tmp_path) == []


async def test_replay_damaged_recording_counts_as_missing(tmp_path):
    await _record(tmp_path)
    _files(tmp_path)[0].write_text("{", encoding="utf-8")

    with pytest.raises(RecordingMissing):
        await ReplayModelClient(tmp_path).complete(activity_call())
