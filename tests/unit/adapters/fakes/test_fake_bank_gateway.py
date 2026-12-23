"""What the bank fake adds beyond the shared suite: a record of calls, failures on demand, and the service's rules."""

import datetime as dt

import pytest

from aml_agent.adapters.fakes import FakeBankGateway
from aml_agent.contracts import CallContext, GuardrailViolation, RecordInvalid, ScreeningTimeout, ServiceUnavailable
from tests.contract.suites.bank import suite_world

CTX = CallContext(alert_id="ALR-W001", component="flow")


def _gateway(world=None):
    return FakeBankGateway(world if world is not None else suite_world())


# ---------- calls ----------
async def test_fake_records_each_call_with_its_context():
    gateway = _gateway()

    await gateway.get_transaction(CTX, "TX-1000001")

    assert [(call.method, call.ctx) for call in gateway.calls] == [("get_transaction", CTX)]


async def test_fake_never_sends_a_refused_document_request():
    gateway = _gateway()
    await gateway.get_alert(CTX, "ALR-W001")

    with pytest.raises(GuardrailViolation):
        await gateway.get_document(CTX, "ALR-W001", "DOC-100002")

    assert [call.method for call in gateway.calls] == ["get_alert"]


async def test_fake_refuses_a_document_before_the_alert_was_read():
    with pytest.raises(GuardrailViolation):
        await _gateway().get_document(CTX, "ALR-W001", "DOC-100001")


# ---------- failures on demand ----------
async def test_fail_next_raises_the_error_given():
    gateway = _gateway()
    gateway.fail_next("get_transaction", ServiceUnavailable("down"))

    with pytest.raises(ServiceUnavailable):
        await gateway.get_transaction(CTX, "TX-1000001")


async def test_fail_next_fails_only_the_times_asked():
    gateway = _gateway()
    gateway.fail_next("get_transaction", ServiceUnavailable("down"))
    with pytest.raises(ServiceUnavailable):
        await gateway.get_transaction(CTX, "TX-1000001")

    transaction = await gateway.get_transaction(CTX, "TX-1000001")

    assert transaction.tx_id == "TX-1000001"


def test_fail_next_refuses_a_method_the_gateway_does_not_have():
    with pytest.raises(ValueError, match="no method file_report"):
        _gateway().fail_next("file_report", ServiceUnavailable("down"))


# ---------- the service's rules ----------
async def test_screening_attempts_are_counted_by_name_across_alerts():
    gateway = _gateway()
    with pytest.raises(ScreeningTimeout):
        await gateway.search_screening(CTX, "Corran Mills Ltd")

    search = await gateway.search_screening(CallContext(alert_id="ALR-W002", component="screening"), "Corran Mills")

    assert search.hits == ()


async def test_ledger_read_lists_a_duplicated_transaction_once():
    world = suite_world()
    world["transactions"].append(dict(world["transactions"][0]))

    ledger = await _gateway(world).list_account_transactions(
        CTX, "NMB-1000001", dt.date(2026, 6, 1), dt.date(2026, 6, 1)
    )

    assert [tx.tx_id for tx in ledger.transactions] == ["TX-1000001"]


async def test_record_missing_a_required_field_raises_record_invalid():
    world = suite_world()
    del world["transactions"][1]["amount_usd"]

    with pytest.raises(RecordInvalid):
        await _gateway(world).get_transaction(CTX, "TX-1000002")


async def test_ledger_keeps_valid_records_and_names_an_invalid_one():
    world = suite_world()
    del world["transactions"][1]["amount_usd"]

    ledger = await _gateway(world).list_account_transactions(
        CTX, "NMB-1000001", dt.date(2026, 6, 1), dt.date(2026, 6, 3)
    )

    assert [record.record_id for record in ledger.invalid] == ["TX-1000002"]


def test_fake_does_not_change_the_world_it_was_given():
    world = suite_world()

    FakeBankGateway(world).fail_next("health", ServiceUnavailable("down"))

    assert world == suite_world()


async def test_get_document_reports_a_missing_file_listed_in_the_manifest():
    from aml_agent.contracts import NotFound

    world = suite_world()
    del world["documents"]["DOC-100001"]
    gateway = _gateway(world)
    await gateway.get_alert(CTX, "ALR-W001")

    with pytest.raises(NotFound):
        await gateway.get_document(CTX, "ALR-W001", "DOC-100001")


async def test_ledger_for_an_unknown_account_is_not_empty():
    from aml_agent.contracts import NotFound

    date = dt.date(2026, 6, 1)

    with pytest.raises(NotFound):
        await _gateway().list_account_transactions(CTX, "NMB-ABSENT", date, date)


async def test_entity_search_keeps_the_id_of_an_unrecognised_entity_type():
    world = suite_world()
    world["entities"]["E"] = {"name": "Missing Type", "entity_id": "E"}

    found = await _gateway(world).search_entities(CTX, name="Missing Type")

    assert [record.record_id for record in found.invalid] == ["E"]


async def test_post_review_for_an_unknown_alert_is_refused():
    from aml_agent.contracts import BadRequest
    from tests.contract.suites.samples import draft

    with pytest.raises(BadRequest, match="unknown_alert"):
        await _gateway().post_review(CTX, "ALR-UNKNOWN", draft(alert_id="ALR-UNKNOWN"))
