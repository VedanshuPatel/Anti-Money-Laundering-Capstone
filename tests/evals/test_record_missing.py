"""`--record` pays only for answers that are not saved yet."""

from evals.build_half import RecordMissing

from tests.contract.suites.samples import activity_call
from tests.evals._silent_model import SilentModel


async def test_record_missing_asks_the_model_for_a_new_input(tmp_path):
    model = SilentModel()

    await RecordMissing(tmp_path, model).complete(activity_call())

    assert model.calls == 1


async def test_record_missing_never_asks_twice_for_the_same_input(tmp_path):
    await RecordMissing(tmp_path, SilentModel()).complete(activity_call())
    model = SilentModel()

    await RecordMissing(tmp_path, model).complete(activity_call())

    assert model.calls == 0
