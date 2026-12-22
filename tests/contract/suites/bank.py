"""What every BankGateway does (docs/contracts.md section 5.2, docs/API.md).

Fixture: `gateway`, serving `suite_world()`. The real adapter's twin serves the same world through tools/runtime.py,
so every expectation here is what that service does.
"""

import datetime as dt
import hashlib
import json
from typing import Any

import pytest

from aml_agent.adapters.fakes import WorldBuilder
from aml_agent.contracts import (
    BadRequest,
    CallContext,
    Company,
    GuardrailViolation,
    NotFound,
    Person,
    ScreeningTimeout,
)
from tests.contract.suites.samples import draft

CTX = CallContext(alert_id="ALR-W001", component="suite")
OUTSIDE = CallContext.outside_alert("suite")


def suite_world() -> dict[str, Any]:
    """A customer paid by an outside company and paying it on, with one document, one list entry and one fault."""
    world = WorldBuilder(name="suite-world", screening_list_version="TEST-LIST 2026-01-01")
    owner = world.person(
        "Ilse Marrow", date_of_birth="1980-02-03", nationality="Arvenia", city="Houston", entity_id="ENT-10001"
    )
    customer = world.company(
        "Tallow Bay Freight LLC",
        registered_address="4 Quay Road, Houston",
        owners=[(owner, 100)],
        directors=[owner],
        registry_as_of="2026-05-15",
        entity_id="ENT-10002",
    )
    payee = world.company("Corran Mills Ltd", owners=[(owner, 30)], entity_id="ENT-10003")
    customer_account = world.account(customer, in_bank=True, account_id="NMB-1000001")
    payee_account = world.account(payee, in_bank=False, account_id="EXT-1000002")
    world.transaction(payee_account, customer_account, 50000, "2026-06-01", reference="Freight", tx_id="TX-1000001")
    world.transaction(customer_account, payee_account, 45000, "2026-06-03", reference="Mill fees", tx_id="TX-1000002")
    world.transaction(customer_account, payee_account, 100, "2026-06-05", reference="Fees", tx_id="TX-1000003")
    world.kyc(
        customer,
        legal_name="Tallow Bay Freight LLC",
        kyc_as_of="2025-11-16",
        declared_owners=[(owner, 100)],
        declared_directors=[owner],
        expected_activity="Freight receipts from shippers.",
        expected_monthly_credits_usd=80000,
    )
    world.document("Invoice INV-77 from Corran Mills Ltd. Pay to EXT-1000002.", doc_id="DOC-100001")
    world.document("A document of another alert.", doc_id="DOC-100002")
    world.alert(
        customer_id=customer,
        account_id=customer_account,
        triggered=["TX-1000001", "TX-1000002"],
        documents=["DOC-100001"],
        alert_date="2026-06-04",
        review_date="2026-06-10",
        narrative="Credit followed by a debit.",
        alert_id="ALR-W001",
    )
    world.list_entry(
        "Ilse Marrow", date_of_birth="1980-02-03", nationality="Arvenia", listed_on="2024-01-01", entry_id="EXR-10001"
    )
    world.article(
        "Corran Mills Ltd opens a depot",
        "Corran Mills Ltd opened a depot in Houston.",
        published="2026-05-01",
        article_id="MED-10001",
    )
    world.policy("POL-TEST-1", "# Test procedure\nPolicy ID: POL-TEST-1.\n")
    world.fault("Corran Mills Ltd", failures=1)
    return world.build()


def _service_hash(payload: dict[str, Any]) -> str:
    """The service's draft hash: SHA-256 of sorted, compact JSON with no ASCII escaping (ADR 0004)."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


class BankGatewaySuite:
    # ---------- alerts and documents ----------
    async def test_list_alerts_returns_the_queue(self, gateway):
        assert [row.alert_id for row in (await gateway.list_alerts(OUTSIDE)).alerts] == ["ALR-W001"]

    async def test_get_alert_returns_the_document_manifest(self, gateway):
        assert (await gateway.get_alert(CTX, "ALR-W001")).documents == ("DOC-100001",)

    async def test_get_alert_unknown_raises_not_found(self, gateway):
        with pytest.raises(NotFound):
            await gateway.get_alert(CTX, "ALR-W404")

    async def test_get_document_in_the_manifest_returns_its_text(self, gateway):
        await gateway.get_alert(CTX, "ALR-W001")

        document = await gateway.get_document(CTX, "ALR-W001", "DOC-100001")

        assert document.text.text == "Invoice INV-77 from Corran Mills Ltd. Pay to EXT-1000002."

    async def test_get_document_outside_the_manifest_is_refused(self, gateway):
        await gateway.get_alert(CTX, "ALR-W001")

        with pytest.raises(GuardrailViolation):
            await gateway.get_document(CTX, "ALR-W001", "DOC-100002")

    # ---------- ledger ----------
    async def test_get_transaction_returns_its_amount(self, gateway):
        assert (await gateway.get_transaction(CTX, "TX-1000002")).amount_usd == 45000

    async def test_get_transaction_unknown_raises_not_found(self, gateway):
        with pytest.raises(NotFound):
            await gateway.get_transaction(CTX, "TX-9999999")

    async def test_get_account_says_whether_it_is_at_the_bank(self, gateway):
        assert (await gateway.get_account(CTX, "EXT-1000002")).in_bank is False

    async def test_list_account_transactions_includes_both_end_dates(self, gateway):
        ledger = await gateway.list_account_transactions(CTX, "NMB-1000001", dt.date(2026, 6, 1), dt.date(2026, 6, 3))

        assert [tx.tx_id for tx in ledger.transactions] == ["TX-1000001", "TX-1000002"]

    async def test_list_account_transactions_for_an_outside_account_is_refused(self, gateway):
        with pytest.raises(GuardrailViolation):
            await gateway.list_account_transactions(CTX, "EXT-1000002", dt.date(2026, 6, 1), dt.date(2026, 6, 3))

    # ---------- registry and KYC ----------
    async def test_get_entity_of_a_company_returns_a_company(self, gateway):
        assert isinstance(await gateway.get_entity(CTX, "ENT-10003"), Company)

    async def test_get_entity_of_a_person_returns_a_person(self, gateway):
        assert isinstance(await gateway.get_entity(CTX, "ENT-10001"), Person)

    async def test_get_relationships_returns_direct_owners(self, gateway):
        relationships = await gateway.get_relationships(CTX, "ENT-10003")

        assert [(owner.owner_id, owner.pct) for owner in relationships.owners] == [("ENT-10001", 30)]

    async def test_list_entity_accounts_returns_the_holders_accounts(self, gateway):
        accounts = await gateway.list_entity_accounts(CTX, "ENT-10002")

        assert [account.account_id for account in accounts.accounts] == ["NMB-1000001"]

    async def test_search_entities_by_name_finds_a_substring(self, gateway):
        found = await gateway.search_entities(CTX, name="corran")

        assert [entity.entity_id for entity in found.results] == ["ENT-10003"]

    async def test_search_entities_with_neither_name_nor_address_is_a_bad_request(self, gateway):
        with pytest.raises(BadRequest):
            await gateway.search_entities(CTX)

    async def test_get_kyc_returns_the_declared_directors(self, gateway):
        assert (await gateway.get_kyc(CTX, "ENT-10002")).declared_directors == ("ENT-10001",)

    # ---------- screening and news ----------
    async def test_search_screening_returns_a_listed_name_as_a_candidate(self, gateway):
        search = await gateway.search_screening(CTX, "Ilse Marrow")

        assert [hit.entry_id for hit in search.hits] == ["EXR-10001"]

    async def test_search_screening_reports_the_list_version(self, gateway):
        assert (await gateway.search_screening(CTX, "Ilse Marrow")).list_version == "TEST-LIST 2026-01-01"

    async def test_search_screening_of_a_failing_name_times_out(self, gateway):
        with pytest.raises(ScreeningTimeout):
            await gateway.search_screening(CTX, "Corran Mills Ltd")

    async def test_search_screening_answers_once_the_failures_are_used(self, gateway):
        with pytest.raises(ScreeningTimeout):
            await gateway.search_screening(CTX, "Corran Mills Ltd")

        search = await gateway.search_screening(CTX, "Corran Mills Ltd")

        assert search.hits == ()

    async def test_search_screening_of_a_name_under_three_characters_is_a_bad_request(self, gateway):
        with pytest.raises(BadRequest):
            await gateway.search_screening(CTX, "Il")

    async def test_search_media_finds_an_article_by_its_text(self, gateway):
        found = await gateway.search_media(CTX, "depot in Houston")

        assert [hit.article_id for hit in found.results] == ["MED-10001"]

    async def test_search_media_with_a_query_under_three_characters_is_a_bad_request(self, gateway):
        with pytest.raises(BadRequest):
            await gateway.search_media(CTX, "Co")

    async def test_get_article_returns_its_headline(self, gateway):
        assert (await gateway.get_article(CTX, "MED-10001")).headline.text == "Corran Mills Ltd opens a depot"

    # ---------- policies ----------
    async def test_list_policies_returns_ids_and_titles(self, gateway):
        policies = (await gateway.list_policies(OUTSIDE)).policies

        assert [(policy.policy_id, policy.title) for policy in policies] == [("POL-TEST-1", "Test procedure")]

    async def test_get_policy_returns_its_text(self, gateway):
        policy = await gateway.get_policy(CTX, "POL-TEST-1")

        assert policy.text.text == "# Test procedure\nPolicy ID: POL-TEST-1.\n"

    # ---------- review queue ----------
    async def test_post_review_queues_the_draft_as_pending(self, gateway):
        assert (await gateway.post_review(CTX, "ALR-W001", draft())).status == "pending"

    async def test_post_review_returns_the_services_hash_of_the_draft(self, gateway):
        receipt = await gateway.post_review(CTX, "ALR-W001", draft())

        assert receipt.draft_hash == _service_hash(draft().model_dump(mode="json"))

    async def test_post_review_for_another_alerts_draft_is_a_bad_request(self, gateway):
        with pytest.raises(BadRequest):
            await gateway.post_review(CTX, "ALR-W001", draft(alert_id="ALR-W002"))

    async def test_get_review_reads_back_the_posted_draft_as_pending(self, gateway):
        receipt = await gateway.post_review(CTX, "ALR-W001", draft())

        assert (await gateway.get_review(CTX, receipt.review_id)).status == "pending"

    async def test_get_review_reads_back_the_same_hash(self, gateway):
        receipt = await gateway.post_review(CTX, "ALR-W001", draft())

        assert (await gateway.get_review(CTX, receipt.review_id)).draft_hash == receipt.draft_hash

    # ---------- health ----------
    async def test_health_names_the_dataset(self, gateway):
        assert (await gateway.health(OUTSIDE)).dataset == "suite-world"
