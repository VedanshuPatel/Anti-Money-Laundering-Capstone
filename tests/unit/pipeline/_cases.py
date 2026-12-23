"""One alert that needs every step, and simple stand-ins for the agents that are passed in.

The customer has a funnel whose activity the model calls consistent, one explanation of the payment and one article
about a victim. So the engine closes it, and the documents and the article are read twice.
"""

import asyncio
from pathlib import Path

from aml_agent.adapters.fakes import FakeBankGateway, FakeClock, FakeModelClient, MemoryJournal, MemoryTraceSink
from aml_agent.contracts import (
    ActivityJudgment,
    DocReading,
    Draft,
    PolicyReview,
    ReviewResult,
)
from aml_agent.pipeline.alert import AlertPipeline
from aml_agent.pipeline.parts import Parts
from aml_agent.pipeline.tracing import TracingBankGateway, TracingModelClient
from aml_agent.prompts.registry import PromptRegistry
from tests.unit.agents._articles import story
from tests.unit.agents._flow_worlds import Case
from tests.unit.policy._config import RULINGS, TABLE, live_policies

ALERT = "ALR-W001"
OTHER = "ALR-W002"
PROMPTS = Path(__file__).resolve().parents[3] / "config" / "prompts"
EXPECTED = "Many small receipts from private customers"
PASSED = ReviewResult(passed=True, failures=())
REFUSED = ReviewResult.model_validate(
    {"passed": False, "failures": [{"check": "facts", "field": "narrative", "detail": "wrong amount"}]}
)

PAYEES = {"": "PAYEEHOUSE", "M": "MARKERCORP"}
"""The payee of each customer, by the prefix of its IDs."""


def _article(prefix):
    return story(name=f"{PAYEES[prefix]} Ltd", kind="company", age=None, city=None, region="Ireland", role="victim")


def reading(**stated):
    """A document reading with only these fields stated. Each quote is the whole test document."""
    fields = {name: {"value": None, "quote": None} for name in DocReading.model_fields}
    fields |= {"invoice_numbers": [], "account_numbers": [], "invoice_accounts": []}
    fields |= {name: {"value": value, "quote": EXPLANATION} for name, value in stated.items()}
    return DocReading.model_validate(fields)


EXPLANATION = "The customer explains that this payment was a loan repayment."
READ = reading(kind="customer_explanation", stated_purpose="other")


# ---------- the world ----------
def _add_alert(case, prefix, alert_id, review_date, credits):
    customer, payee = f"{prefix}CUST", PAYEES[prefix]
    world = case.world
    if prefix:
        case.holder(customer)
        case.account(customer, f"NMB-{prefix}C")
    world.company(f"{payee} Ltd", entity_id=payee, jurisdiction="Ireland", registration_id=f"{prefix}1")
    case.account(payee, f"EXT-{payee}")
    for sender in (f"{prefix}S{n}" for n in range(6)):
        world.person(f"Private {sender}", entity_id=sender)
        case.account(sender, f"EXT-{sender}")
    world.kyc(customer, kyc_as_of="2026-01-05", expected_activity=EXPECTED)
    for n in range(credits):
        case.pay(f"TX-{prefix}C{n}", f"EXT-{prefix}S{n % 6}", f"NMB-{prefix}C", 100, n)
    case.pay(f"TX-{prefix}1", f"NMB-{prefix}C", f"EXT-{payee}", 800, 8)
    source, _ = _article(prefix)
    world.article(source.headline.text, source.text.text, published=source.published)
    world.alert(
        customer_id=customer,
        account_id=f"NMB-{prefix}C",
        triggered=[f"TX-{prefix}1"],
        alert_date="2026-07-30",
        review_date=review_date,
        documents=[world.document(EXPLANATION)],
        alert_id=alert_id,
    )


def world(*, review_date="2026-08-09", credits=8, second_alert=False, listed=None):
    case = Case()
    for policy in live_policies():
        case.world.policy(policy.policy_id, policy.text.text)
    _add_alert(case, "", ALERT, review_date, credits)
    if second_alert:
        _add_alert(case, "M", OTHER, review_date, credits)
    if listed:
        case.world.list_entry(listed, kind="company", jurisdiction="Ireland")
    return case.world.build()


# ---------- the agents passed in ----------
class StandInWriter:
    """Writes the facts into the draft as they are, and records what it was given."""

    def __init__(self):
        self.given = []

    async def write(self, facts, decision, review, sources, failures):
        self.given.append((facts, failures))
        return note(facts, decision, f"Draft {len(self.given)} about {facts.alert.customer_id}")


def note(facts, decision, narrative="Written by code"):
    return Draft(
        alert_id=facts.alert.alert_id,
        disposition=decision.disposition,
        reasons=decision.reasons,
        policy_ids=decision.policy_ids,
        flow_path=facts.flow.path,
        beneficial_owners=facts.ownership.beneficial_owners,
        screening_result=facts.screening.outcome,
        adverse_media=facts.screening.media_outcome,
        citations=(),
        follow_ups=(),
        narrative=narrative,
    )


class StandInReviewer:
    """Gives the results it is told to, then passes everything."""

    def __init__(self, *results):
        self._results = list(results)

    async def review(self, draft, facts, sources, parameters, opinion):
        return self._results.pop(0) if self._results else PASSED


async def _no_dispute(facts, decision, sources):
    return PolicyReview(checks=(), gaps=())


# ---------- the run ----------
def answers(judgment="consistent", second=READ, count=2):
    fit = ActivityJudgment.model_validate({"judgment": judgment, "quote": EXPECTED})
    about = [
        lambda call: ARTICLE_OF[next(block.content.source_id for block in call.data if block.label == "article_text")]
    ] * count
    return {
        "document_facts": [READ] * count,
        "document_second_read": [second] * count,
        "funnel_activity": [fit] * count,
        "article_facts": about,
        "article_second_read": about,
    }


ARTICLE_OF = {
    "MED-00001": _article("")[1],
    "MED-00002": _article("M")[1],
}


class Run:
    """A pipeline over fakes. Give it another run's bank and journal to continue where that run stopped."""

    def __init__(self, bank=None, *, journal=None, model=None, reviewer=None, rulings=RULINGS):
        self.bank = bank or FakeBankGateway(world())
        self.journal = journal or MemoryJournal()
        self.model = model or FakeModelClient(answers())
        self.writer = StandInWriter()
        self.trace = MemoryTraceSink()
        clock = FakeClock()
        self.pipeline = AlertPipeline(
            bank=TracingBankGateway(self.bank, self.trace, clock),
            model=TracingModelClient(self.model, self.trace, clock, primary="fake"),
            journal=self.journal,
            trace=self.trace,
            clock=clock,
            prompts=PromptRegistry(PROMPTS),
            settings_table=TABLE,
            rulings=rulings,
            parts=Parts(
                policy_review=_no_dispute,
                case_writer=self.writer.write,
                start_review=lambda: (reviewer or StandInReviewer()).review,
                code_note=lambda facts, decision, review, sources: note(facts, decision),
            ),
        )

    async def start(self, alert_id=ALERT):
        return await self.pipeline.run(alert_id)

    def asked(self, method):
        return [call for call in self.bank.calls if call.method == method]


class Stopped(Exception):  # noqa: N818
    """The process stops here."""


class StoppingJournal(MemoryJournal):
    """Stops the run just after the named step of the named alert is saved. `saved` lists every step saved."""

    def __init__(self, stop_after=None, alert_id=ALERT):
        super().__init__()
        self.stop_after, self._alert_id = stop_after, alert_id
        self.saved = []

    async def save_step(self, alert_id, step, payload, graph_snapshot):
        await super().save_step(alert_id, step, payload, graph_snapshot)
        self.saved.append((alert_id, step))
        if step == self.stop_after and alert_id == self._alert_id:
            self.stop_after = None
            raise Stopped


class StopsInOwnership(FakeBankGateway):
    """The process stops while Ownership reads the KYC profile. A document takes longer to arrive."""

    async def get_kyc(self, ctx, customer_id):
        raise Stopped

    async def get_document(self, ctx, alert_id, doc_id):
        await asyncio.sleep(0.01)
        return await super().get_document(ctx, alert_id, doc_id)
