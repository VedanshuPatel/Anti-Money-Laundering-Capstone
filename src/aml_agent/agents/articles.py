"""Search the bank's news corpus and read each article in isolation."""

import re
from collections.abc import Mapping
from dataclasses import dataclass

from aml_agent.agents.media import match_article, resolve_articles
from aml_agent.contracts import (
    AdverseMedia,
    Article,
    ArticleFacts,
    ArticleReading,
    CallContext,
    Company,
    ConfigInvalid,
    Entity,
    ModelCallContext,
    Relevance,
    Step,
    UntrustedText,
)
from aml_agent.ports import BankGateway, ModelClient
from aml_agent.prompts.assembly import assemble_call
from aml_agent.prompts.registry import PromptRegistry


@dataclass(frozen=True)
class ArticleReader:
    model: ModelClient
    prompts: PromptRegistry
    policy_reference: UntrustedText

    async def read(self, ctx: CallContext, article: Article) -> ArticleReading:
        definition = self.prompts.load("article_facts")
        if definition.output_model is not ArticleReading:
            raise ConfigInvalid("Invalid article prompt output model")
        call = assemble_call(
            definition,
            {
                "headline": article.headline,
                "article_text": article.text,
                "policy_reference": self.policy_reference,
            },
            ModelCallContext(alert_id=ctx.alert_id, step=Step.SCREENING, agent=ctx.component),
        )
        answer = (await self.model.complete(call)).parsed
        if not isinstance(answer, ArticleReading):
            raise ConfigInvalid("Unexpected article output")
        return answer


async def review_news(
    ctx: CallContext,
    bank: BankGateway,
    reader: ArticleReader,
    queries: Mapping[str, tuple[str, ...]],
    registry: Mapping[str, Entity],
) -> tuple[tuple[ArticleFacts, ...], AdverseMedia]:
    subjects: dict[str, list[str]] = {}
    for subject, forms in queries.items():
        for name in forms:
            subjects.setdefault(name, []).append(subject)
            if isinstance(registry.get(subject), Company):
                stem = re.sub(r",?\s+(?:LLC|Inc|Ltd|Limited|Corp|Corporation|Co|Company|PLC)\.?$", "", name, flags=re.I)
                if stem != name and len(stem) >= 3:
                    subjects.setdefault(stem, []).append(subject)

    by_article: dict[str, dict[str, None]] = {}
    for name, ids in subjects.items():
        response = await bank.search_media(ctx, name)
        for hit in response.results:
            by_article.setdefault(hit.article_id, {}).update(dict.fromkeys(ids))

    facts = []
    for article_id, targets in by_article.items():
        article = await bank.get_article(ctx, article_id)
        reading = await reader.read(ctx, article)
        for subject in targets:
            facts.append(match_article(registry[subject], article, reading, set()))
    articles = resolve_articles(facts)
    if any(item.relevance == Relevance.RELEVANT for item in articles):
        return articles, AdverseMedia.RELEVANT
    return articles, AdverseMedia.DISCOUNTED if articles else AdverseMedia.NONE
