"""No bank name or account leaves in a model call, and the agents and the trace still see the real text."""

import asyncio
import json
import re
from datetime import date

import pytest

from aml_agent.adapters.fakes import (
    FakeBankGateway,
    FakeClock,
    FakeModelClient,
    MemoryJournal,
    MemoryTraceSink,
    WorldBuilder,
)
from aml_agent.agents import documents
from aml_agent.contracts import (
    ActivityJudgment,
    CallContext,
    CaseProse,
    Company,
    DataBlock,
    DocReading,
    GuardrailViolation,
    KycProfile,
    ModelInvalidOutput,
    Person,
    QuoteSupport,
    UntrustedText,
)
from aml_agent.guardrails.pii_table import PiiTable
from aml_agent.observability.summary import STEP_SAVED
from aml_agent.pipeline.alert import AlertPipeline
from aml_agent.pipeline.masking import (
    NO_BANK_DATA,
    SENT_UNMASKED,
    MaskingModelClient,
    case_table,
    masking_with,
)
from aml_agent.pipeline.tracing import TracingBankGateway, TracingModelClient
from aml_agent.policy.company_suffixes import load_company_suffixes
from aml_agent.prompts.registry import PromptRegistry
from aml_agent.resilience.screening import normalize_name
from tests.contract.suites.samples import activity_call
from tests.unit.pipeline._cases import ALERT, PROMPTS, answers, reading, world
from tests.unit.pipeline.test_review_pipeline import _opinion
from tests.unit.policy._config import RULINGS
from tests.unit.policy._config import TABLE as SETTINGS
from tests.unit.policy._facts import case

TEXT = "Freight receipts from Tarn Hollow Metals LLC"
TABLE = PiiTable({"ENT-1": ("Tarn Hollow Metals LLC",)})
SUFFIXES = load_company_suffixes()


def _call(text=TEXT, label="findings", prompt_id="case_writer"):
    call = activity_call()
    block = DataBlock(label=label, content=UntrustedText(text=text, source_id="ENT-9"))
    return call.model_copy(update={"data": (block,), "prompt": call.prompt.model_copy(update={"prompt_id": prompt_id})})


def _quoting(call):
    """A model that quotes the whole block it was sent."""
    return ActivityJudgment(judgment="consistent", quote=call.data[0].content.text)


def _model(answer=_quoting, prompt_id="case_writer"):
    return FakeModelClient({prompt_id: [answer] * 2})


# ---------- the client ----------
async def test_platform_gets_the_placeholder_and_the_agent_gets_the_exact_quote():
    model = _model()

    with masking_with(TABLE):
        result = await MaskingModelClient(model).complete(_call())

    assert model.calls[0].data[0].content.text == "Freight receipts from [[ENT-1]]"
    assert result.parsed.quote == TEXT


async def test_trace_outside_the_mask_keeps_the_real_name():
    trace = MemoryTraceSink()
    client = TracingModelClient(MaskingModelClient(_model()), trace, FakeClock(), primary="fake")

    with masking_with(TABLE):
        await client.complete(_call())

    assert [entry.output["quote"] for entry in trace.entries(ALERT)] == [TEXT]


async def test_trace_records_the_text_the_platform_got():
    trace, model = MemoryTraceSink(), _model()
    client = TracingModelClient(MaskingModelClient(model), trace, FakeClock(), primary="fake")

    with masking_with(TABLE):
        await client.complete(_call())

    [entry] = trace.entries(ALERT)
    assert (entry.sent, entry.sent[0].content.text) == (model.calls[0].data, "Freight receipts from [[ENT-1]]")


async def test_trace_records_the_text_of_a_call_that_failed():
    trace = MemoryTraceSink()
    client = TracingModelClient(
        MaskingModelClient(_model(ModelInvalidOutput("bad"))), trace, FakeClock(), primary="fake"
    )

    with masking_with(TABLE), pytest.raises(ModelInvalidOutput):
        await client.complete(_call())

    [entry] = trace.entries(ALERT)
    assert (entry.error, entry.sent[0].content.text) == ("ModelInvalidOutput", "Freight receipts from [[ENT-1]]")


async def test_trace_of_a_refused_call_records_no_text_even_after_one_that_was_sent():
    trace = MemoryTraceSink()
    client = TracingModelClient(MaskingModelClient(_model()), trace, FakeClock(), primary="fake")
    with masking_with(TABLE):
        await client.complete(_call())

    with pytest.raises(GuardrailViolation):
        await client.complete(_call())

    assert [entry.sent is None for entry in trace.entries(ALERT)] == [False, True]


async def test_calls_side_by_side_each_record_their_own_text():
    trace = MemoryTraceSink()
    client = TracingModelClient(MaskingModelClient(_model()), trace, FakeClock(), primary="fake")

    async def one(text):
        with masking_with(TABLE):
            await client.complete(_call(text))

    await asyncio.gather(one("First receipts for the year"), one("Second receipts for the year"))

    assert all(entry.sent[0].content.text == entry.output["quote"] for entry in trace.entries(ALERT))


async def test_call_without_a_table_is_never_sent():
    model = _model()

    with pytest.raises(GuardrailViolation):
        await MaskingModelClient(model).complete(_call())

    assert model.calls == []


async def test_prompt_added_later_is_masked_unless_someone_exempts_it():
    model = _model(prompt_id="a_new_prompt")

    with masking_with(TABLE):
        await MaskingModelClient(model).complete(_call(prompt_id="a_new_prompt"))

    assert "Tarn" not in model.calls[0].data[0].content.text


@pytest.mark.parametrize("prompt_id", sorted(NO_BANK_DATA))
async def test_public_news_goes_out_as_it_is_and_needs_no_table(prompt_id):
    model = _model(prompt_id=prompt_id)

    await MaskingModelClient(model).complete(_call(prompt_id=prompt_id))

    assert model.calls[0].data[0].content.text == TEXT


@pytest.mark.parametrize("label", ["policies", "policy_reference"])
async def test_policy_text_is_not_changed(label):
    model = _model()

    with masking_with(TABLE):
        await MaskingModelClient(model).complete(_call(label=label))

    assert model.calls[0].data[0].content.text == TEXT


async def test_invented_placeholder_is_invalid_output_without_case_text():
    model = _model(ActivityJudgment(judgment="consistent", quote="Receipts from [[ENT-7]]"))

    with masking_with(TABLE), pytest.raises(ModelInvalidOutput) as error:
        await MaskingModelClient(model).complete(_call())

    assert "ENT-7" not in str(error.value)


@pytest.mark.parametrize(
    ("prompt", "label", "facts"),
    [
        pytest.param(
            "policy_review",
            "case_facts",
            {"ownership": {"owners_by_entity": {"ENT-8": [{"owner_id": "ENT-1"}]}}},
            id="policy-owner",
        ),
        pytest.param(
            "case_writer",
            "findings",
            {"ownership": {"owners_by_entity": {"ENT-8": [{"chains": [["ENT-1"]]}]}}},
            id="ownership-chain",
        ),
        pytest.param("case_writer", "findings", {"flow": {"path": ["ENT-1"]}}, id="flow-path"),
        pytest.param(
            "case_writer",
            "findings",
            {"screening": {"parties": [{"found_through": ["ENT-1"]}]}},
            id="screening-link",
        ),
        pytest.param(
            "case_writer",
            "findings",
            {"ownership": {"owners_by_entity": {"ENT-1": []}}},
            id="entity-map-key",
        ),
        pytest.param(
            "case_writer",
            "findings",
            {"ownership": {"as_of_dates": [{"system": "registry", "record_id": "ENT-1"}]}},
            id="registry-reference",
        ),
    ],
)
async def test_masking_bracketed_entity_id_returns_only_the_id(prompt: str, label: str, facts: dict):
    call = _call(json.dumps(facts), label=label, prompt_id=prompt)
    reply = ActivityJudgment(judgment="consistent", quote="Check [[ENT-1]].")
    client = MaskingModelClient(_model(reply, prompt_id=prompt))

    with masking_with(TABLE):
        result = await client.complete(call)

    assert result.parsed.quote == "Check ENT-1."


async def test_masking_sent_name_takes_precedence_over_its_bare_id():
    facts = {"ownership": {"party_requests": [{"entity_id": "ENT-1", "name": {"text": TEXT}}]}}
    reply = ActivityJudgment(judgment="consistent", quote="[[ENT-1]]")
    client = MaskingModelClient(_model(reply))

    with masking_with(TABLE):
        result = await client.complete(_call(json.dumps(facts)))

    assert result.parsed.quote == "Tarn Hollow Metals LLC"


@pytest.mark.parametrize(
    ("label", "data", "placeholder"),
    [
        pytest.param("findings", {"alert": {"narrative": "ENT-1"}}, "[[ENT-1]]", id="free-text"),
        pytest.param("case_facts", {"document_texts": {"DOC-3": "ENT-1"}}, "[[ENT-1]]", id="document-in-facts"),
        pytest.param("document_text", {"ownership": {"beneficial_owners": ["ENT-1"]}}, "[[ENT-1]]", id="json-document"),
        pytest.param(
            "findings",
            {"ownership": {"as_of_dates": [{"system": "document", "record_id": "ENT-1"}]}},
            "[[ENT-1]]",
            id="unrelated-record",
        ),
        pytest.param("findings", {"flow": {"path": ["ENT-10"]}}, "[[ENT-1]]", id="partial-id"),
        pytest.param("findings", {"flow": {"path": ["ENT-1"]}}, "[[ENT-1#2]]", id="invented-spelling"),
        pytest.param("findings", {"flow": {"path": ["ACCOUNT-1"]}}, "[[ACCOUNT-1]]", id="wrong-kind"),
    ],
)
async def test_masking_unissued_placeholder_is_rejected(label: str, data: dict, placeholder: str):
    call = _call(json.dumps(data), label=label)
    reply = ActivityJudgment(judgment="consistent", quote=placeholder)
    client = MaskingModelClient(_model(reply))

    with masking_with(TABLE), pytest.raises(ModelInvalidOutput):
        await client.complete(call)


async def test_masking_entity_id_from_an_earlier_call_is_rejected():
    reply = ActivityJudgment(judgment="consistent", quote="[[ENT-1]]")
    client = MaskingModelClient(FakeModelClient({"case_writer": [_quoting, reply]}))

    with masking_with(TABLE):
        await client.complete(_call(json.dumps({"flow": {"path": ["ENT-1"]}})))

        with pytest.raises(ModelInvalidOutput):
            await client.complete(_call("{}"))


async def test_alerts_side_by_side_use_their_own_table():
    model = _model()
    client = MaskingModelClient(model)

    async def one(entity_id):
        with masking_with(PiiTable({entity_id: ("Tarn Hollow Metals LLC",)})):
            await asyncio.sleep(0)
            return await client.complete(_call())

    await asyncio.gather(one("ENT-1"), one("ENT-2"))

    assert sorted(call.data[0].content.text[-9:] for call in model.calls) == ["[[ENT-1]]", "[[ENT-2]]"]


def test_no_prompt_with_bank_data_is_sent_unmasked():
    assert not SENT_UNMASKED


# ---------- a whole alert ----------
PAYEE, ACCOUNT = "PAYEEHOUSE Ltd", "EXT-PAYEEHOUSE"
MASKED = (
    "document_facts",
    "document_second_read",
    "funnel_activity",
    "policy_review",
    "case_writer",
    "quote_support",
    "narrative_support",
)


def _prose(call):
    """A writer that names the payee and its account the only way it can."""
    findings = json.loads(next(b.content.text for b in call.data if b.label == "findings"))
    payee = next(p["name"]["text"] for p in findings["ownership"]["party_requests"] if p["entity_id"] == "PAYEEHOUSE")
    account = findings["flow"]["hops"][-1]["to_account"]
    return CaseProse(
        reasoning=f"The transfer to {payee} reached {account}.",
        innocent_explanation="An ordinary repayment is possible.",
        assumptions="This assumes the records are complete. A missing record could change the result.",
        next_check="The analyst should check the loan agreement.",
        follow_ups=(),
    )


def _supported(call):
    pairs = json.loads(call.data[0].content.text)
    return QuoteSupport.model_validate({"checks": [{"index": p["index"], "verdict": "supported"} for p in pairs]})


async def _whole_alert():
    model = FakeModelClient(
        {
            **answers(),
            "policy_review": [_opinion],
            "case_writer": [_prose],
            "quote_support": [_supported],
            "narrative_support": [lambda call: call.output_model.model_validate({"issues": []})],
        }
    )
    trace, journal, clock = MemoryTraceSink(), MemoryJournal(), FakeClock()
    pipeline = AlertPipeline(
        bank=TracingBankGateway(FakeBankGateway(world()), trace, clock),
        model=TracingModelClient(MaskingModelClient(model), trace, clock, primary="fake"),
        journal=journal,
        trace=trace,
        clock=clock,
        prompts=PromptRegistry(PROMPTS),
        settings_table=SETTINGS,
        rulings=RULINGS,
    )
    await pipeline.run(ALERT)
    (draft,) = await journal.posted_drafts()
    sent = {prompt: [c for c in model.calls if c.prompt.prompt_id == prompt] for prompt in MASKED}
    return draft, sent, trace


async def test_whole_alert_sends_no_payee_name_or_account_to_any_masked_call():
    _, sent, _ = await _whole_alert()

    leaks = [
        (prompt, block.label)
        for prompt, calls in sent.items()
        for call in calls
        for block in call.data
        if PAYEE.casefold() in block.content.text.casefold() or ACCOUNT in block.content.text
    ]

    assert (leaks, [len(calls) for calls in sent.values()]) == ([], [1] * 7)


async def test_whole_alert_gives_the_analyst_and_the_trace_the_real_names():
    draft, _, trace = await _whole_alert()
    written = [entry.output["reasoning"] for entry in trace.entries(ALERT) if entry.prompt_id == "case_writer"]

    sentence = f"The transfer to {PAYEE} reached {ACCOUNT}."
    assert (sentence in draft.narrative, written, "[[" in draft.model_dump_json()) == (True, [sentence], False)


async def test_documents_are_read_only_after_ownership_has_found_the_names():
    _, _, trace = await _whole_alert()

    order = [(entry.step, entry.input_source.split()[0]) for entry in trace.entries(ALERT)]
    assert order.index(("ownership", STEP_SAVED)) < order.index(("documents", "get_document"))


# ---------- a document ----------
SUPPLIER, CONTACT, PAID = "Tarn Hollow Metals LLC", "Ines Calloway", "EXT-0018023"
CALLBACK = (
    "Bank callback log dated 2026-08-02. We called the supplier using the number in our bank directory. "
    f"{CONTACT}, treasurer of {SUPPLIER}, confirmed collection of INV-8023 into EXT 0018023."
)


async def _read_callback():
    def read(call):
        """Copies what it was sent, as a model would."""
        text = next(b.content.text for b in call.data if b.label == "document_text")
        name, account = re.search(r"directory\. (\S+),", text)[1], re.search(r"into (\S+)\.$", text)[1]
        fields = {n: {"value": None, "quote": None} for n in DocReading.model_fields}
        fields |= {"invoice_numbers": [{"value": "INV-8023", "quote": text}]}
        fields |= {"account_numbers": [{"value": account, "quote": text}], "invoice_accounts": []}
        fields |= {"confirmed_by": {"value": name, "quote": text}, "result": {"value": "confirmed", "quote": text}}
        return DocReading.model_validate(fields)

    world, day = WorldBuilder(), date(2026, 8, 12)
    doc_id = world.document(CALLBACK)
    alert_id = world.alert(
        customer_id="C-1", account_id="A-1", triggered=["T-1"], alert_date=day, review_date=day, documents=[doc_id]
    )
    bank, model = FakeBankGateway(world.build()), FakeModelClient({"document_facts": [read]})
    table = PiiTable({"ENT-1": (SUPPLIER,), "ENT-2": (CONTACT,)}, accounts=[PAID])
    with masking_with(table):
        found = await documents.run(
            await bank.get_alert(CallContext(alert_id=alert_id, component="documents"), alert_id),
            bank=bank,
            model=MaskingModelClient(model),
            prompts=PromptRegistry(PROMPTS),
            credited_account=PAID,
            payment_date=day,
            policy_reference=UntrustedText(text="Section 4", source_id="POL-ALERT-2026"),
        )
    return found.documents[0].reading, model.calls


async def test_document_read_gets_no_name_or_account():
    _, calls = await _read_callback()

    sent = " ".join(block.content.text for call in calls for block in call.data)
    assert [text for text in (SUPPLIER, CONTACT, PAID, "0018023") if text in sent] == []


async def test_document_facts_pass_the_quote_checks_with_the_real_text():
    reading, calls = await _read_callback()

    assert (reading.confirmed_by.value, reading.confirmed_by.quote, reading.account_numbers[0].value) == (
        CONTACT,
        CALLBACK,
        "EXT 0018023",
    )
    assert (reading.names_account(PAID), len(calls)) == (True, 1)  # nothing had to be asked again


# ---------- the table of a case ----------
def _company(entity_id, name):
    return Company.model_validate({"entity_id": entity_id, "type": "company", "name": name})


def _customer_table(*others: Company) -> PiiTable:
    facts = case()
    customer = _company(facts.alert.customer_id, "Bridge Hill Traders Ltd")
    parties = {party.entity_id: party for party in (customer, *others)}
    return case_table(facts.alert, facts.flow, parties, SUFFIXES)


async def _sent_document(table: PiiTable, text: str, prompt_id: str = "document_facts") -> str:
    model = _model(prompt_id=prompt_id)
    with masking_with(table):
        await MaskingModelClient(model).complete(_call(text, "document_text", prompt_id))
    return model.calls[0].data[0].content.text


@pytest.mark.parametrize("prompt_id", ["document_facts", "document_second_read"])
async def test_document_read_identifies_the_alert_customer_by_role(prompt_id: str):
    table = _customer_table(_company("ENT-8", "Old Wharf Ltd"))
    text = "Old Wharf Ltd sent the letter via Bridge Hill Traders Ltd."

    sent = await _sent_document(table, text, prompt_id)

    assert sent == "[[ENT-8]] sent the letter via [[CUSTOMER-1]]."


async def test_document_read_restores_the_exact_customer_spelling_in_a_quote():
    text = "Delivered by BRIDGE  HILL TRADERS."
    call = _call(text, "document_text", "document_facts")
    reply = ActivityJudgment(judgment="consistent", quote="Delivered by [[CUSTOMER-1#2]].")
    client = MaskingModelClient(_model(reply, "document_facts"))

    with masking_with(_customer_table()):
        result = await client.complete(call)

    assert result.parsed.quote == text


async def test_document_read_keeps_a_shared_name_neutral():
    table = _customer_table(_company("ENT-8", "Bridge Hill Traders LLC"))

    sent = await _sent_document(table, "Delivered by Bridge Hill Traders.")

    assert sent == "Delivered by [[NAME-1]]."


async def test_document_read_protects_a_literal_customer_placeholder():
    table = _customer_table()

    sent = await _sent_document(table, "[[CUSTOMER-1]] signed for Bridge Hill Traders Ltd.")

    assert sent == "[[TEXT-1]] signed for [[CUSTOMER-1]]."


async def test_document_read_reserves_the_customer_token_for_the_alert_customer():
    table = _customer_table(_company("CUSTOMER-1", "Old Wharf Ltd"))

    sent = await _sent_document(table, "Old Wharf Ltd signed for Bridge Hill Traders Ltd.")

    assert sent == "[[PARTY-2]] signed for [[CUSTOMER-1]]."


async def test_document_read_restores_distinct_parties_when_a_fallback_label_is_taken():
    table = _customer_table(_company("CUSTOMER-1", "Old Wharf Ltd"), _company("PARTY-2", "Gray Stone Inc"))
    text = "Old Wharf Ltd and Gray Stone Inc signed for Bridge Hill Traders Ltd."
    model = _model(prompt_id="document_facts")

    with masking_with(table):
        result = await MaskingModelClient(model).complete(_call(text, "document_text", "document_facts"))

    assert result.parsed.quote == text


async def test_document_read_rejects_a_customer_token_when_no_customer_name_was_sent():
    reply = ActivityJudgment(judgment="consistent", quote="Delivered by [[CUSTOMER-1]].")
    client = MaskingModelClient(_model(reply, "document_facts"))

    with masking_with(_customer_table()), pytest.raises(ModelInvalidOutput):
        await client.complete(_call("See attached.", "document_text", "document_facts"))


@pytest.mark.parametrize("prompt_id", ["case_writer", "policy_review", "narrative_support"])
async def test_structured_case_reviews_keep_the_customer_entity_link(prompt_id: str):
    facts = case()
    customer = _company(facts.alert.customer_id, "Bridge Hill Traders Ltd")
    table = case_table(facts.alert, facts.flow, {customer.entity_id: customer}, SUFFIXES)
    model = _model(prompt_id=prompt_id)
    call = _call(customer.name.text, "case_facts" if prompt_id == "policy_review" else "findings", prompt_id)

    with masking_with(table):
        await MaskingModelClient(model).complete(call)

    assert model.calls[0].data[0].content.text == f"[[{customer.entity_id}]]"


def _masked(text, entities=(), documents=None, **more):
    facts = case("2026-08-09")
    table = case_table(
        facts.alert, facts.flow, {e.entity_id: e for e in entities}, SUFFIXES, documents=documents, **more
    )
    return table.masker().mask(text)


@pytest.mark.parametrize(
    "written", ["Calloway, Ines", "I. Calloway", "Ms Calloway", "Mr. Calloway", "INES CALLOWAY", "Ines Calloway"]
)
def test_case_table_knows_the_usual_forms_of_a_person(written):
    person = Person.model_validate({"entity_id": "ENT-2", "type": "person", "name": "Ines Marie Calloway"})

    assert _masked(f"Signed by {written} today", [person]) == "Signed by [[ENT-2#2]] today"


@pytest.mark.parametrize(
    ("registered", "written"),
    [
        pytest.param("Mira Solano", "Solano, Mira", id="surname-first"),
        pytest.param("Solano, Mira", "Mira Solano", id="registered-surname-first"),
        pytest.param("Mira Solano", "Solano Mira", id="surname-first-without-comma"),
        pytest.param("Mira Solano", "Solano,Mira", id="no-space-after-comma"),
        pytest.param("Mira Solano", "SOLANO,Mira", id="uppercase-surname-without-space"),
        pytest.param("Mira Jade Solano", "Solano, Mira Jade", id="full-given-names"),
    ],
)
def test_case_table_masks_the_entire_person_name_in_either_order(registered: str, written: str):
    person = Person.model_validate({"entity_id": "ENT-2", "type": "person", "name": registered})

    masked = _masked(f"Signed by {written} today", [person])

    assert masked == "Signed by [[ENT-2#2]] today"


def test_case_table_keeps_a_name_with_a_suffix_without_guessing_a_reversal():
    registered = "Solano, Mira, Jr."
    person = Person.model_validate({"entity_id": "ENT-2", "type": "person", "name": registered})

    masked = _masked(f"Signed by {registered} today", [person])

    assert masked == "Signed by [[ENT-2]] today"


def test_case_table_restores_the_exact_surname_first_spelling():
    facts = case("2026-08-09")
    person = Person.model_validate({"entity_id": "ENT-2", "type": "person", "name": "Mira Solano"})
    masker = case_table(facts.alert, facts.flow, {"ENT-2": person}, SUFFIXES).masker()
    quote = "Signed by SOLANO,  Mira today."
    masker.mask(quote)

    restored = masker.restore("[[ENT-2#2]]")

    assert restored == "SOLANO,  Mira"


def test_case_table_does_not_reverse_company_names():
    company = _company("ENT-1", "Mira Solano")

    masked = _masked("Solano, Mira", [company])

    assert masked == "Solano, Mira"


def test_case_table_knows_a_company_without_its_legal_ending():
    assert _masked("Tarn Hollow Metals wrote", [_company("ENT-1", "Tarn Hollow Metals LLC")]) == "[[ENT-1#2]] wrote"


def test_case_table_does_not_take_a_one_word_stem_from_another_company():
    entities = [_company("ENT-1", "Tarnhollow Ltd")]

    assert _masked("Tarnhollow Shipping Group", entities) == "Tarnhollow Shipping Group"


def _kyc_profile(customer_id: str) -> KycProfile:
    return KycProfile.model_validate(
        {
            "customer_id": customer_id,
            "legal_name": "Old Quay Traders Ltd",
            "kyc_as_of": "2026-01-01",
            "declared_owners": [],
            "declared_directors": [],
            "declared_related_parties": [],
        }
    )


def test_case_table_has_the_kyc_legal_name():
    kyc = _kyc_profile("ENT-5")

    assert _masked("Old Quay Traders Ltd", kyc=kyc) == "[[ENT-5]]"


async def test_document_read_recognises_the_customer_from_kyc_alone():
    facts = case()
    table = case_table(facts.alert, facts.flow, {}, SUFFIXES, kyc=_kyc_profile(facts.alert.customer_id))

    sent = await _sent_document(table, "Delivered by Old Quay Traders Ltd.")

    assert sent == "Delivered by [[CUSTOMER-1]]."


def test_case_table_has_every_account_on_the_path():
    facts = case("2026-08-09")
    accounts = {facts.alert.account_id, *(hop.to_account for hop in facts.flow.hops)}

    masked = _masked(" ; ".join(accounts))

    assert not [account for account in accounts if len(account) >= 5 and account in masked]


@pytest.mark.parametrize(
    ("kind", "name"),
    [
        ("company", "Tarn Hollow Group LLC"),
        ("company", "Tarn-Hollow & Sons Holdings Ltd"),
        ("company", "Tarnhollow Ltd"),
        ("person", "Élodie Martin"),
        ("person", "Sean O'Neil"),
    ],
)
def test_case_table_hides_the_spelling_a_party_was_screened_under(kind, name):
    party = (Company if kind == "company" else Person).model_validate(
        {"entity_id": "ENT-1", "type": kind, "name": name}
    )

    assert _masked(f"Attempts were {normalize_name(name)} #1 (200).", [party]) == "Attempts were [[ENT-1#2]] #1 (200)."


@pytest.mark.parametrize(
    ("confirmer", "hidden"),
    [
        ("Otto Brandt", True),
        ("María de la Cruz", True),
        ("Élodie Martin", True),
        ("Ludwig van Beethoven", True),
        ("Åsa Öberg", True),
        ("Gianni d'Angelo", True),
        ("Omar al-Rashid", True),
        ("李 小龙", True),
        ("李小龙", True),
        pytest.param("Solano, Mira", True, id="family-name-first"),
        pytest.param("de la Cruz, María", True, id="particle-surname-first"),
        pytest.param("Wheatear Ovens, Accounts Receivable", False, id="company-and-department"),
        pytest.param("Avery Lake, Treasurer", False, id="person-and-role"),
        pytest.param("Acme, Accounts Receivable", False, id="one-word-company-and-department"),
        pytest.param("Supplier, Bank", False, id="roles-separated-by-comma"),
        pytest.param("Smith, Ann, Jr", False, id="multiple-commas"),
        pytest.param("Officer 42", False, id="role-with-number"),
        pytest.param("Ann 42", False, id="name-with-digit"),
        ("the supplier", False),
        ("The Supplier", False),
        ("supplier's treasurer", False),
        ("treasurer", False),
    ],
)
def test_case_table_hides_a_confirmer_only_when_it_is_a_name(confirmer, hidden):
    facts = case("2026-08-09")
    doc = {"doc_id": "DOC-1", "reading": reading(confirmed_by=confirmer).model_dump(mode="json")}
    documents = type(facts.documents).model_validate({**facts.documents.model_dump(mode="json"), "documents": [doc]})

    assert (confirmer not in _masked(f"Spoke to {confirmer}", documents=documents)) is hidden


@pytest.mark.parametrize(
    ("confirmed_by", "written"),
    [
        pytest.param("Mira Solano", "Solano, Mira", id="surname-first-in-quote"),
        pytest.param("Solano, Mira", "Mira Solano", id="surname-first-in-record"),
    ],
)
def test_case_table_masks_both_orders_of_a_document_only_confirmer(confirmed_by: str, written: str):
    facts = case("2026-08-09")
    doc = {"doc_id": "DOC-1", "reading": reading(confirmed_by=confirmed_by).model_dump(mode="json")}
    documents = type(facts.documents).model_validate({**facts.documents.model_dump(mode="json"), "documents": [doc]})

    masked = _masked(f"{confirmed_by} signed as {written}.", documents=documents)

    assert masked == "[[PERSON-1]] signed as [[PERSON-1#2]]."


def test_case_table_masks_company_confirmer_as_party_without_inventing_person_aliases():
    facts = case("2026-08-09")
    confirmer = "Bramblecote Timber Group LLC"
    doc = {"doc_id": "DOC-1", "reading": reading(confirmed_by=confirmer).model_dump(mode="json")}
    documents = type(facts.documents).model_validate({**facts.documents.model_dump(mode="json"), "documents": [doc]})

    masked = _masked(
        "Seller: Bramblecote Timber Group LLC (Bramblecote Timber Group), not Bramblecote LLC.",
        documents=documents,
    )

    assert masked == "Seller: [[PARTY-1]] ([[PARTY-1#2]]), not Bramblecote LLC."


def test_case_table_keeps_existing_entity_id_when_known_company_is_also_confirmer():
    facts = case("2026-08-09")
    known = Company.model_validate({"entity_id": "ENT-1", "type": "company", "name": "Bramblecote Timber Group LLC"})
    doc = {"doc_id": "DOC-1", "reading": reading(confirmed_by=known.name.text).model_dump(mode="json")}
    documents = type(facts.documents).model_validate({**facts.documents.model_dump(mode="json"), "documents": [doc]})

    masked = _masked("Seller: Bramblecote Timber Group LLC.", [known], documents=documents)

    assert masked == "Seller: [[ENT-1]]."


@pytest.mark.parametrize(
    "confirmer",
    [
        pytest.param("Bramblecote Timber Group, LLC", id="comma-before-suffix"),
        pytest.param("Bramblecote Timber Group, L.L.C.", id="comma-and-dotted-suffix"),
    ],
)
def test_case_table_keeps_existing_entity_id_when_company_confirmer_differs_only_by_punctuation(confirmer: str):
    facts = case("2026-08-09")
    known = Company.model_validate({"entity_id": "ENT-1", "type": "company", "name": "Bramblecote Timber Group LLC"})
    doc = {"doc_id": "DOC-1", "reading": reading(confirmed_by=confirmer).model_dump(mode="json")}
    documents = type(facts.documents).model_validate({**facts.documents.model_dump(mode="json"), "documents": [doc]})

    masked = _masked(
        f"Seller: Bramblecote Timber Group LLC, also {confirmer} and Bramblecote Timber Group.",
        [known],
        documents=documents,
    )

    assert masked == "Seller: [[ENT-1]], also [[ENT-1#2]] and [[ENT-1#3]]."
