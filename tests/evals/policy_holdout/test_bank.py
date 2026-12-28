"""Exercise the full candidate library with the unmodified kit and the agent's real HTTP adapter."""

import json
from datetime import date
from decimal import Decimal

import pytest
import pytest_asyncio

from aml_agent.adapters.bank.http import open_bank_gateway
from aml_agent.adapters.fakes import FakeClock
from aml_agent.contracts import CallContext, ScreeningTimeout
from evals.policy_holdout import worlds
from tests.evals._kit_service import free_port, kit_service

pytestmark = [pytest.mark.slow, pytest.mark.eval, pytest.mark.asyncio]


@pytest.fixture(scope="module")
def library():
    return worlds.combine(worlds.build())


@pytest.fixture(scope="module")
def service(tmp_path_factory, library):
    root = tmp_path_factory.mktemp("candidate_api")
    (root / "dataset.json").write_text(json.dumps(library))
    with kit_service(root, root / "state.sqlite", free_port()) as url:
        yield url


@pytest_asyncio.fixture
async def bank(service):
    async with open_bank_gateway(service, clock=FakeClock(), breaker_failures=5, probe_seconds=30) as client:
        yield client


def context(alert_id):
    return CallContext(alert_id=alert_id, component="local-api-check")


SERVICE = CallContext.outside_alert("local-api-check")


async def test_real_gateway_can_read_every_document_from_its_own_manifest(bank, library):
    received = {}
    for summary in (await bank.list_alerts(SERVICE)).alerts:
        ctx = context(summary.alert_id)
        detail = await bank.get_alert(ctx, summary.alert_id)
        for doc_id in detail.documents:
            document = await bank.get_document(ctx, detail.alert_id, doc_id)
            received[doc_id] = document.text.text

    assert received == library["documents"]


async def test_real_gateway_reads_all_kyc_comparison_text(bank, library):
    results = {}
    for alert in library["alerts"]:
        profile = await bank.get_kyc(context(alert["alert_id"]), alert["customer_id"])
        results[profile.customer_id] = profile.expected_activity.text

    assert results == {key: value["expected_activity"] for key, value in library["kyc"].items()}


async def test_real_gateway_can_see_all_debits_and_credits_from_an_in_bank_account(bank, library):
    payments = {}
    for account in library["accounts"].values():
        if not account["in_bank"]:
            continue
        ledger = await bank.list_account_transactions(
            SERVICE, account["account_id"], date(2025, 1, 1), date(2026, 12, 31)
        )
        payments.update({tx.tx_id: Decimal(str(tx.amount_usd)) for tx in ledger.transactions})

    assert payments == {row["tx_id"]: Decimal(str(row["amount_usd"])) for row in library["transactions"]}


async def test_real_gateway_resolves_each_trigger_and_its_account_holders(bank, library):
    endpoints = {}
    for row in library["alerts"]:
        ctx = context(row["alert_id"])
        debit = await bank.get_transaction(ctx, row["triggered_transactions"][-1])
        account = await bank.get_account(ctx, debit.to_account)
        entity = await bank.get_entity(ctx, account.holder_id)
        endpoints[row["alert_id"]] = entity.entity_id

    credits = {tx["tx_id"]: tx["to_account"] for tx in library["transactions"]}
    assert endpoints == {
        row["alert_id"]: library["accounts"][credits[row["triggered_transactions"][-1]]]["holder_id"]
        for row in library["alerts"]
    }


async def test_real_gateway_preserves_ownership_percentages_and_directors(bank, library):
    links = {}
    expected = {}
    for eid, entity in library["entities"].items():
        if entity["type"] != "company":
            continue
        details = await bank.get_relationships(SERVICE, eid)
        links[eid] = ([(o.owner_id, o.pct) for o in details.owners], list(details.directors))
        expected[eid] = ([(o["owner_id"], o["pct"]) for o in entity["owners"]], entity["directors"])

    assert links == expected


async def test_real_gateway_reads_the_same_nine_policies_that_the_reviewers_saw(bank):
    index = await bank.list_policies(SERVICE)

    actual = {p.policy_id: (await bank.get_policy(SERVICE, p.policy_id)).text.text for p in index.policies}

    assert actual == worlds.policies()


async def test_real_gateway_can_retrieve_each_article_by_a_registered_subject(bank, library):
    available = set()
    for case in worlds.build():
        if not case.world["media"]:
            continue
        for row in case.world["entities"].values():
            result = await bank.search_media(context(case.aid), row["name"])
            available.update(r.article_id for r in result.results)

    received = {key: (await bank.get_article(SERVICE, key)).text.text for key in available}

    assert received == {key: article["text"] for key, article in library["media"].items()}


async def test_real_screening_returns_both_ordinary_and_alias_records(bank, library):
    observed = set()
    for entry in library["screening_list"]:
        name = (entry.get("aliases") or [entry["name"]])[0]
        answer = await bank.search_screening(SERVICE, name)
        observed.update(hit.entry_id for hit in answer.hits)

    assert observed == {row["entry_id"] for row in library["screening_list"]}


async def test_real_screening_outage_remains_on_all_three_attempts(bank, library):
    (name,) = library["faults"]
    failures = []
    for _ in range(3):
        try:
            await bank.search_screening(SERVICE, name)
        except ScreeningTimeout:
            failures.append(name)

    assert failures == [name] * 3
