"""Fresh article inputs with a broad verbatim quote for every labelled fact."""

from aml_agent.contracts import Article, ArticleReading


def story(
    *,
    name="Mira Holt",
    kind="person",
    age=43,
    city="Dublin",
    nationality=None,
    associate=None,
    published="2026-05-15",
    status="charged",
    role="accused",
    offence="bribery",
    category=None,
    uncovered=(),
    region=None,
    number=None,
    key="N",
    injection="",
):
    values = {
        "subject_name": name,
        "subject_kind": kind,
        "age": age,
        "city": city,
        "nationality": nationality,
        "jurisdiction": region,
        "registration_id": number,
        "allegation": offence,
        "subject_role": role,
        "status": status,
        "offence": category,
    }
    text = "Report on " + ", ".join(str(v) for v in (*values.values(), associate) if v is not None) + "."
    source = Article.model_validate(
        {"article_id": key, "published": published, "headline": "Weekly court updates", "text": text + injection}
    )
    fields = {k: {"value": v, "quote": text if v is not None else None} for k, v in values.items()}
    fields["named_associates"] = [{"value": associate, "quote": text}] if associate else []
    fields["uncovered_charges"] = [{"value": charge, "quote": text} for charge in uncovered]
    return source, ArticleReading.model_validate(fields)
