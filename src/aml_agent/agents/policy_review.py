"""Review a saved decision without giving a model a way to change it (BP-09)."""

import json
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from aml_agent.contracts import (
    AlertQueue,
    Article,
    CaseFacts,
    ConfigInvalid,
    Decision,
    Document,
    GuardrailViolation,
    KycProfile,
    ModelCallContext,
    ModelInvalidOutput,
    ModelRefused,
    ModelTruncated,
    Policy,
    PolicyReview,
    Step,
    UntrustedText,
)
from aml_agent.guardrails.policy_evidence import check_review
from aml_agent.policy.authority import readable_documents
from aml_agent.policy.editions import policies_in_force
from aml_agent.ports import ModelClient
from aml_agent.prompts.assembly import assemble_call
from aml_agent.prompts.registry import PromptRegistry


@dataclass(frozen=True)
class CaseSources:
    """Records already retrieved for this alert. Neither writing step calls the bank."""

    policies: Sequence[Policy]
    documents: Sequence[Document] = ()
    articles: Sequence[Article] = ()
    kyc: KycProfile | None = None
    queue: AlertQueue | None = None

    def related_alert_ids(self, facts: CaseFacts) -> tuple[str, ...]:
        """B-09 uses queue summaries only. No other alert's data goes to a model."""
        if self.queue is None:
            return ()
        return tuple(
            sorted(
                {
                    row.alert_id
                    for row in self.queue.alerts
                    if row.customer_id == facts.alert.customer_id and row.alert_id != facts.alert.alert_id
                }
            )
        )

    def policy_texts(self, facts: CaseFacts, decision: Decision) -> dict[str, str]:
        texts = policies_in_force(self.policies, facts.alert.review_date)
        if decision.policy_ids != facts.editions.policy_ids or not set(decision.policy_ids).issubset(texts):
            raise GuardrailViolation("Decision and effective policy sources disagree")
        return texts

    def document_texts(self, facts: CaseFacts) -> dict[str, str]:
        return {d.doc_id: d.text.text for d in self.documents if d.doc_id in facts.alert.documents}

    def article_texts(self, facts: CaseFacts) -> dict[str, tuple[str, str]]:
        reviewed = {item.article_id for item in facts.screening.articles}
        return {a.article_id: (a.headline.text, a.text.text) for a in self.articles if a.article_id in reviewed}

    def passages(self, facts: CaseFacts) -> dict[str, tuple[str, ...]]:
        """Keep each source within this alert and keep article headlines separate from bodies."""
        policies = policies_in_force(self.policies, facts.alert.review_date)
        passages: dict[str, tuple[str, ...]] = {key: (text,) for key, text in policies.items()}
        passages.update({key: (text,) for key, text in self.document_texts(facts).items()})
        passages.update(self.article_texts(facts))
        return passages

    def review_facts(self, facts: CaseFacts) -> dict[str, Any]:
        data = findings(facts)
        for article in data["screening"]["articles"]:
            # Worked out from the registry's birth date. `age_match` says what the rule needs.
            article.pop("expected_age", None)
        data["document_texts"] = self.document_texts(facts)
        data["article_texts"] = {
            key: {"headline": headline, "text": text} for key, (headline, text) in self.article_texts(facts).items()
        }
        if self.kyc is not None:
            if self.kyc.customer_id != facts.alert.customer_id:
                raise GuardrailViolation("KYC record belongs to another customer")
            data["kyc"] = self.kyc.model_dump(mode="json", include={"declared_related_parties", "expected_activity"})
        return data


def findings(facts: CaseFacts) -> dict[str, Any]:
    """Keep the funnel counts in the decision. Omit raw ledger rows and the spelling each name was searched under."""
    attempts = {"parties": {"__all__": {"attempts": {"__all__": {"name_key"}}}}}
    data = facts.model_dump(mode="json", exclude={"flow": {"funnel": {"credits", "debits"}}, "screening": attempts})
    data["documents"]["documents"] = [doc.model_dump(mode="json") for doc in readable_documents(facts)]
    return data


def labelled(values: Mapping[str, object], alert_id: str) -> dict[str, UntrustedText]:
    """The data blocks of a writing call, the same on every run of the same case (ADR 0006).

    Retrieval and attempt clocks live only in the case file. So do search IDs: the service makes up a new one for every
    screening search, and a note must never name one.
    """
    searches = set(_search_ids(values))

    def stable(value: object) -> object:
        if isinstance(value, dict):
            return {
                k: stable(v)
                for k, v in value.items()
                if k not in ("retrieved_at", "at", "search_id") and not (k == "record_id" and v in searches)
            }
        if isinstance(value, list):
            return [stable(v) for v in value]
        return value

    return {
        key: UntrustedText(text=json.dumps(stable(value), ensure_ascii=False, sort_keys=True), source_id=alert_id)
        for key, value in values.items()
    }


def _search_ids(value: object) -> Iterator[str]:
    """Every search ID in the case facts."""
    if isinstance(value, dict):
        if isinstance(value.get("search_id"), str):
            yield value["search_id"]
        for item in value.values():
            yield from _search_ids(item)
    elif isinstance(value, list):
        for item in value:
            yield from _search_ids(item)


@dataclass(frozen=True)
class PolicyReviewer:
    model: ModelClient
    prompts: PromptRegistry

    async def review(self, facts: CaseFacts, decision: Decision, sources: CaseSources) -> PolicyReview:
        """Ask once more on invalid output. Leave any exhausted failure to the pipeline (OP-42)."""
        policies = sources.policy_texts(facts, decision)
        definition = self.prompts.load("policy_review")
        if definition.output_model is not PolicyReview:
            raise ConfigInvalid("Expected PolicyReview")
        alert_id = facts.alert.alert_id
        call = assemble_call(
            definition,
            labelled(
                {
                    "policies": policies,
                    "case_facts": sources.review_facts(facts),
                    "decision": decision.model_dump(mode="json"),
                },
                alert_id,
            ),
            ModelCallContext(alert_id=alert_id, step=Step.POLICY_REVIEW, agent="policy_review"),
        )

        async def read() -> PolicyReview:
            result = (await self.model.complete(call)).parsed
            if not isinstance(result, PolicyReview):
                raise ConfigInvalid("Unexpected policy review output")
            return check_review(result, decision, policies)

        try:
            return await read()
        except (ModelInvalidOutput, ModelRefused, ModelTruncated):
            return await read()
