"""`--record` pays only for answers that are not saved yet, and never leaves a refused answer saved."""

from evals.build_half import RecordMissing

from aml_agent.adapters.model.replay import ReplayModelClient
from tests.contract.suites.samples import activity_call
from tests.evals._silent_model import SilentModel


# ---------- a new input, and one that is saved ----------
async def test_record_missing_asks_the_model_for_a_new_input(tmp_path):
    model = SilentModel()

    await RecordMissing(tmp_path, model).complete(activity_call())

    assert model.calls == 1


async def test_record_missing_in_a_later_run_replays_what_is_saved(tmp_path):
    await RecordMissing(tmp_path, SilentModel()).complete(activity_call())
    model = SilentModel()

    await RecordMissing(tmp_path, model).complete(activity_call())

    assert model.calls == 0


# ---------- the same input again in one run: the agent refused the answer and tries again ----------
async def test_record_missing_asks_the_model_again_when_an_input_repeats(tmp_path):
    model = SilentModel()
    client = RecordMissing(tmp_path, model)
    await client.complete(activity_call())

    await client.complete(activity_call())

    assert model.calls == 2


async def test_record_missing_replaces_a_saved_answer_when_an_input_repeats(tmp_path):
    await RecordMissing(tmp_path, SilentModel(name="refused")).complete(activity_call())
    client = RecordMissing(tmp_path, SilentModel(name="accepted"))
    await client.complete(activity_call())
    await client.complete(activity_call())

    saved = await ReplayModelClient(tmp_path).complete(activity_call())

    assert saved.model == "accepted"
