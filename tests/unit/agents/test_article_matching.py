"""Subject identification and news resolution boundaries, POL-SCREEN-2026 §7."""

import pytest

from tests.unit.agents._articles import story
from tests.unit.agents._screening import company, person


@pytest.mark.parametrize(
    ("entity", "printed", "details", "expected"),
    [
        pytest.param(person("P", "Alix Bloom"), "Alex Bloom", {}, "relevant", id="person-at-0.90"),
        pytest.param(person("P", "Mira Holt"), "Holt, Mira", {}, "relevant", id="person-surname-first"),
        pytest.param(person("P", "Mira Holt"), "Mira Hols", {}, "discounted", id="person-below-0.90"),
        pytest.param(person("P", "Alix Bloom"), "Alex Bloom", {"age": 44}, "discounted", id="needs-two"),
        pytest.param(company("C", "Tern Power"), "Tern Powar", {"region": "Ireland"}, "relevant", id="company-at-0.90"),
        pytest.param(company("C", "Tern Power"), "Term Powar", {"region": "Ireland"}, "discounted", id="company-below"),
        pytest.param(company("C", "Tern Power"), "Tern Powar", {}, "discounted", id="needs-one"),
    ],
)
def test_article_name_threshold_still_requires_the_other_identifiers(entity, printed, details, expected):
    from aml_agent.agents.media import match_article

    article, reading = story(name=printed, kind=entity.type, **details)

    result = match_article(entity, article, reading, set())

    assert result.relevance == expected


@pytest.mark.parametrize(
    ("age", "location", "company_name", "wanted"),
    [
        pytest.param(43, "Dublin", None, "relevant", id="before-birthday"),
        pytest.param(44, "Dublin", None, "discounted", id="OP-15-one-year-off"),
        pytest.param(43, "Belfast", None, "discounted", id="insufficient"),
        pytest.param(43, None, "Sky Ferry Ltd", "relevant", id="director-company"),
        pytest.param(43, None, "Wye Ferry Ltd", "discounted", id="other-company"),
    ],
)
def test_match_article_person_requires_two_identifiers_on_publication_date(age, location, company_name, wanted):
    from aml_agent.agents.media import match_article

    entity = person("P", "Mira Holt")
    article, reading = story(age=age, city=location, associate=company_name, published="2026-05-15")

    facts = match_article(entity, article, reading, {"Sky Ferry Ltd"})

    assert facts.relevance == wanted


@pytest.mark.parametrize(
    ("published", "reported", "comparison"),
    [
        pytest.param("2026-05-15", 43, (43, True), id="before-birthday"),
        pytest.param("2026-05-16", 43, (44, False), id="one-year-off-on-birthday"),
        pytest.param("2026-05-17", 44, (44, True), id="after-birthday"),
        pytest.param("1982-05-16", 0, (0, True), id="newborn"),
    ],
)
def test_article_records_age_at_publication(published, reported, comparison):
    from aml_agent.agents.media import match_article

    subject = person("P", "Mira Holt", birth="1982-05-16")
    article, reading = story(age=reported, published=published)

    facts = match_article(subject, article, reading, set())

    assert (facts.expected_age, facts.age_match) == comparison


@pytest.mark.parametrize(
    ("subject", "details"),
    [
        pytest.param(person("P", "Mira Holt", birth=None), {}, id="missing-birth-date"),
        pytest.param(person("P", "Mira Holt", birth="2027-03-10"), {}, id="born-after-publication"),
        pytest.param(person("P", "Mira Holt"), {"age": None}, id="no-reported-age"),
        pytest.param(person("P", "Leah Ross"), {}, id="unrelated-person"),
        pytest.param(company("C", "Sky Ferry"), {"name": "Sky Ferry", "kind": "company"}, id="company"),
    ],
)
def test_article_omits_age_comparison_when_unavailable(subject, details):
    from aml_agent.agents.media import match_article

    article, reading = story(**details)

    facts = match_article(subject, article, reading, set())

    assert (facts.expected_age, facts.age_match) == (None, None)


@pytest.mark.parametrize(
    ("details", "wanted"),
    [
        pytest.param({"region": "Ireland"}, "relevant", id="jurisdiction"),
        pytest.param({"number": "E-30"}, "relevant", id="registration"),
        pytest.param({"associate": "Mira Holt"}, "relevant", id="director"),
        pytest.param({"city": "Dublin"}, "relevant", id="registered-city"),
        pytest.param({"city": "Dub"}, "discounted", id="partial-city"),
        pytest.param({"number": "E-31", "region": "Ireland"}, "discounted", id="M-01-namesake"),
        pytest.param({"name": "Sky Ferry Inc", "region": "Ireland"}, "discounted", id="legal-suffix"),
        pytest.param({}, "discounted", id="name-only"),
    ],
)
def test_match_article_company_requires_legal_name_and_identifier(details, wanted):
    from aml_agent.agents.media import match_article

    entity = company("C", "Sky Ferry Ltd").model_copy(update={"registered_address": _address()})
    source, reading = story(**{"kind": "company", "name": entity.name.text, "age": None, "city": None, **details})

    facts = match_article(entity, source, reading, {"Mira Holt"})

    assert facts.relevance == wanted


@pytest.mark.parametrize(
    ("region", "wanted"),
    [
        pytest.param("United States (Virginia)", "relevant", id="exact-full"),
        pytest.param("Virginia", "relevant", id="state-only"),
        pytest.param("Virginia, United States", "relevant", id="state-then-country"),
        pytest.param("United States, Virginia", "relevant", id="country-then-state"),
        pytest.param("Virginia, US", "relevant", id="state-us"),
        pytest.param("Virginia, U.S.", "relevant", id="state-u-s"),
        pytest.param("Virginia, USA", "relevant", id="state-usa"),
        pytest.param("US (Virginia)", "relevant", id="us-paren-state"),
        pytest.param("Virginia (US)", "relevant", id="state-paren-us"),
        pytest.param("Ohio", "discounted", id="other-state"),
        pytest.param("Ohio, US", "discounted", id="other-state-us"),
        pytest.param("United States (Ohio)", "discounted", id="OP-16-other-full-state"),
        pytest.param("United States", "discounted", id="OP-16-country-only"),
        pytest.param("US", "discounted", id="OP-16-us-only"),
        pytest.param(None, "discounted", id="missing-jurisdiction"),
    ],
)
def test_match_article_company_matches_us_state_jurisdiction_without_ignoring_other_states(region, wanted):
    from aml_agent.agents.media import match_article

    entity = company("C", "Oakshale Automation LLC", region="United States (Virginia)")
    source, reading = story(kind="company", name=entity.name.text, age=None, city=None, region=region)

    facts = match_article(entity, source, reading, set())

    assert facts.relevance == wanted


def _address():
    from aml_agent.contracts import UntrustedText

    return UntrustedText(text="15 Burr Street, Dublin, Ireland", source_id="C")


@pytest.mark.parametrize(
    ("role", "status", "offence", "wanted"),
    [
        pytest.param("accused", "convicted", "sanctions evasion", "relevant", id="conviction"),
        pytest.param("accused", "charged", "evaded U.S. sanctions", "relevant", id="national-sanctions"),
        pytest.param("accused", "alleged", "evading EU financial sanctions", "relevant", id="regional-sanctions"),
        pytest.param("accused", "charged", "evasion of economic sanctions", "relevant", id="economic-sanctions"),
        pytest.param("accused", "charged", "evaded arrest despite sanctions", "discounted", id="unrelated"),
        pytest.param("accused", "alleged", "money laundering", "relevant", id="open-allegation"),
        pytest.param("accused", "charged", "bribery", "relevant", id="pending"),
        pytest.param("victim", "alleged", "fraud", "discounted", id="victim"),
        pytest.param("other", "alleged", "fraud", "discounted", id="other"),
        pytest.param("accused", "withdrawn", "fraud", "discounted", id="withdrawn"),
        pytest.param("accused", "cleared", "bribery", "discounted", id="acquitted"),
        pytest.param("accused", "charged", "safety violations", "discounted", id="M-04-safety"),
        pytest.param("accused", None, None, "discounted", id="unsupported"),
    ],
)
def test_match_article_requires_an_unresolved_financial_allegation(role, status, offence, wanted):
    from aml_agent.agents.media import match_article

    subject = person("P", "Mira Holt")
    source, reading = story(role=role, status=status, offence=offence)

    facts = match_article(subject, source, reading, set())

    assert facts.relevance == wanted


@pytest.mark.parametrize(
    ("offence", "category"),
    [
        pytest.param("laundering the proceeds of drug sales", "financial_crime", id="laundering"),
        pytest.param("misappropriating client funds", "financial_crime", id="misappropriation"),
        pytest.param("false invoicing", "fraud", id="false-invoices"),
        pytest.param("corruption", "bribery", id="corruption"),
        pytest.param("violating U.S. sanctions", "sanctions_evasion", id="sanctions"),
    ],
)
def test_match_article_counts_a_covered_offence_however_it_is_worded(offence, category):
    from aml_agent.agents.media import match_article

    facts = match_article(person("P", "Mira Holt"), *story(offence=offence, category=category), set())

    assert facts.relevance == "relevant"


@pytest.mark.parametrize(
    ("offence", "category", "expected"),
    [
        pytest.param("wire fraud", None, True, id="word-without-category"),
        pytest.param("wire fraud", "other", True, id="word-over-category"),
        pytest.param("laundering", None, True, id="standalone-laundering"),
        pytest.param("safety violations", "other", False, id="other"),
        pytest.param("serious misconduct", None, None, id="unclear"),
        pytest.param(None, None, None, id="no-offence"),
    ],
)
def test_covered_offence_uses_the_words_first_and_then_the_category(offence, category, expected):
    from aml_agent.agents.media import covered_offence

    _, reading = story(offence=offence, category=category)

    assert covered_offence(reading) is expected


@pytest.mark.parametrize(
    ("details", "unclear"),
    [
        pytest.param({}, ("N",), id="open"),
        pytest.param({"offence": None}, ("N",), id="offence-not-named"),
        pytest.param({"category": "other"}, (), id="other-offence"),
        pytest.param({"category": "fraud"}, (), id="covered"),
        pytest.param({"role": "victim"}, (), id="victim"),
        pytest.param({"status": "cleared"}, (), id="cleared"),
        pytest.param({"status": None}, (), id="no-accusation"),
        pytest.param({"age": 60}, (), id="someone-else"),
    ],
)
def test_unclear_offence_needs_an_open_accusation_against_the_subject(details, unclear):
    from aml_agent.agents.media import match_article, unclear_offences

    source, reading = story(**{"offence": "serious misconduct", **details})
    facts = match_article(person("P", "Mira Holt"), source, reading, set())

    assert unclear_offences([facts]) == unclear


def test_unclear_offence_is_settled_by_a_later_withdrawal():
    from aml_agent.agents.media import match_article, unclear_offences

    subject = person("P", "Mira Holt")
    first = match_article(subject, *story(offence="serious misconduct"), set())
    later = story(key="R", offence="serious misconduct", status="withdrawn", published="2027-05-15", age=44)

    assert unclear_offences([first, match_article(subject, *later, set())]) == ()


@pytest.mark.parametrize(
    ("resolution", "expected"),
    [
        pytest.param({"status": "cleared"}, "discounted", id="M-02-acquitted"),
        pytest.param({"status": "withdrawn"}, "discounted", id="M-07-later-withdrawal"),
        pytest.param({"status": "withdrawn", "offence": "fraud"}, "relevant", id="M-03-other-charge"),
        pytest.param({"status": "cleared", "age": 40}, "relevant", id="wrong-person"),
        pytest.param({"status": "cleared", "published": "2026-04-01", "age": 43}, "relevant", id="earlier-case"),
    ],
)
def test_resolve_articles_requires_a_later_resolution_of_the_same_allegation(resolution, expected):
    from aml_agent.agents.media import match_article, resolve_articles

    entity = person("P", "Mira Holt")
    first = match_article(entity, *story(), set())
    later = match_article(entity, *story(**{"key": "N2", "published": "2027-05-15", "age": 44, **resolution}), set())

    result = resolve_articles([later, first])

    assert result[1].relevance == expected


def test_resolve_articles_keeps_an_undated_relevant_article_open():
    from aml_agent.agents.media import match_article, resolve_articles

    subject = person("P", "Mira Holt")
    undated = match_article(subject, *story(), set()).model_copy(update={"published": None})
    later = match_article(subject, *story(key="R", status="withdrawn", published="2027-05-15", age=44), set())

    result = resolve_articles([undated, later])

    assert result[0].relevance == "relevant"


@pytest.mark.parametrize(
    ("charged", "withdrawn", "expected"),
    [
        pytest.param("fraud", "fraud charges", "discounted", id="generic-fraud"),
        pytest.param("wire fraud", "wire, mail, and bank fraud", "discounted", id="shared-noun-after-oxford-comma"),
        pytest.param("wire and mail fraud", "mail fraud", "relevant", id="wire-still-open"),
        pytest.param("wire and mail fraud", "wire fraud", "relevant", id="mail-still-open"),
        pytest.param("wire fraud", "wire and mail fraud charges", "discounted", id="joint-withdrawal"),
        pytest.param("wire, tax and mail fraud", "tax and mail fraud", "relevant", id="partial-withdrawal"),
        pytest.param("bribery and mail fraud", "mail fraud", "relevant", id="separate-offences"),
        pytest.param("bribery and laundering", "bribery", "relevant", id="standalone-laundering-still-open"),
        pytest.param("arson and mail fraud", "mail fraud", "discounted", id="unrelated-offence"),
        pytest.param("wire fraud", "all wire fraud charges", "discounted", id="specific-fraud"),
        pytest.param("mail fraud offences", "mail fraud", "discounted", id="offences-in-original"),
        pytest.param("wire fraud", "charges of wire fraud", "discounted", id="charges-of"),
        pytest.param("wire fraud", "fraud", "relevant", id="unspecific-withdrawal"),
        pytest.param("fraud", "wire fraud", "relevant", id="unspecific-original"),
        pytest.param("tax fraud", "all wire fraud charges", "relevant", id="unrelated-subtype"),
        pytest.param("wire fraud and related charges", "wire fraud", "discounted", id="loose-wording"),
        pytest.param("wire fraud, a felony", "wire fraud", "discounted", id="trailing-clause"),
        pytest.param("false invoicing", "false invoicing", "discounted", id="same-unlisted-wording"),
        pytest.param("false invoicing", "issuing false invoices", "relevant", id="reworded-withdrawal"),
    ],
)
def test_later_withdrawal_must_identify_the_same_charge(charged, withdrawn, expected):
    from aml_agent.agents.media import match_article, resolve_articles

    subject = person("P", "Mira Holt")
    original = match_article(subject, *story(offence=charged, category="fraud"), set())
    update = story(key="R", offence=withdrawn, status="withdrawn", published="2027-05-15", age=44)
    later = match_article(subject, *update, set())

    result = resolve_articles([later, original])

    assert result[1].relevance == expected


@pytest.mark.parametrize(
    ("charged", "withdrawn", "expected"),
    [
        pytest.param("a bribery charge", "every bribery charge", "discounted", id="a-vs-every"),
        pytest.param("invoice fraud", "the single invoice fraud charge", "discounted", id="plain-vs-single"),
        pytest.param(
            "wire fraud and with bribery", "wire fraud and bribery", "discounted", id="leading-with-after-and"
        ),
        pytest.param("wire fraud and with bribery", "bribery", "relevant", id="wire-still-open-after-with-bribery"),
        pytest.param(
            "a single count of wire fraud", "any wire fraud charges", "discounted", id="a-single-count-vs-any"
        ),
        pytest.param(
            "the wire and mail fraud charges",
            "wire fraud and the mail fraud charge",
            "discounted",
            id="leading-the-with-shared-fraud",
        ),
    ],
)
def test_later_withdrawal_strips_leading_determiners_and_prepositions(charged, withdrawn, expected):
    from aml_agent.agents.media import match_article, resolve_articles

    subject = person("P", "Mira Holt")
    original = match_article(subject, *story(offence=charged, category="fraud"), set())
    update = story(key="R", offence=withdrawn, status="withdrawn", published="2027-05-15", age=44)
    later = match_article(subject, *update, set())

    result = resolve_articles([later, original])

    assert result[1].relevance == expected


LAUNDERING = "laundering the proceeds of drug sales"


@pytest.mark.parametrize(
    ("cleared", "listed", "expected"),
    [
        pytest.param("wire fraud", (), "relevant", id="other-charge-open"),
        pytest.param(f"wire fraud and {LAUNDERING}", ("wire fraud", LAUNDERING), "discounted", id="both-withdrawn"),
        pytest.param("wire fraud", ("wire fraud", LAUNDERING), "relevant", id="listed-but-not-in-the-allegation"),
    ],
)
def test_listed_charge_stays_open_until_a_later_article_withdraws_it(cleared, listed, expected):
    from aml_agent.agents.media import match_article, resolve_articles

    subject = person("P", "Mira Holt")
    charged = story(offence=f"wire fraud and {LAUNDERING}", charges=("wire fraud", LAUNDERING))
    update = story(
        key="R",
        offence=cleared,
        charges=listed,
        status="withdrawn",
        published="2027-05-15",
        age=44,
        injection=f" The case also covered {LAUNDERING}.",
    )

    result = resolve_articles([match_article(subject, *charged, set()), match_article(subject, *update, set())])

    assert result[0].relevance == expected


@pytest.mark.parametrize("listed", [("wire and mail fraud",), ("wire fraud", "mail fraud")], ids=["joined", "separate"])
def test_listing_joint_charges_together_or_apart_gives_one_result(listed):
    from aml_agent.agents.media import match_article, resolve_articles

    subject = person("P", "Mira Holt")
    original = match_article(
        subject, *story(offence="wire and mail fraud", injection=" wire fraud", charges=listed), set()
    )
    updates = [
        match_article(subject, *story(key=k, offence=o, status="cleared", published="2027-05-15", age=44), set())
        for k, o in (("W", "wire fraud"), ("M", "mail fraud"))
    ]

    assert resolve_articles([original, *updates])[0].relevance == "discounted"


def test_joint_charges_are_resolved_by_two_separate_withdrawals():
    from aml_agent.agents.media import match_article, resolve_articles

    subject = person("P", "Mira Holt")
    original = match_article(subject, *story(offence="wire and mail fraud"), set())
    wire = story(key="W", offence="wire fraud", status="withdrawn", published="2027-05-15", age=44)
    mail = story(key="M", offence="mail fraud", status="cleared", published="2027-06-15", age=45)
    updates = [match_article(subject, *wire, set()), match_article(subject, *mail, set())]

    result = resolve_articles([original, *updates])

    assert result[0].relevance == "discounted"


@pytest.mark.parametrize("status", ["withdrawn", "cleared"])
def test_resolving_tax_fraud_leaves_wire_fraud_open(status):
    from aml_agent.agents.media import match_article, resolve_articles

    subject = person("P", "Mira Holt")
    wire = match_article(subject, *story(key="W", offence="wire fraud"), set())
    tax = match_article(subject, *story(key="T", offence="tax fraud"), set())
    resolution = story(key="R", offence="tax fraud", status=status, published="2027-05-15", age=44)
    cleared = match_article(subject, *resolution, set())

    result = resolve_articles([wire, tax, cleared])

    assert [item.relevance for item in result] == ["relevant", "discounted", "discounted"]


@pytest.mark.parametrize(("age", "expected"), [(43, "discounted"), (44, "relevant"), (45, "discounted")])
def test_match_article_uses_exact_age_on_the_birthday(age, expected):
    from aml_agent.agents.media import match_article

    subject = person("P", "Mira Holt", birth="1982-05-16")
    article, reading = story(age=age, city="Dublin", published="2026-05-16")

    result = match_article(subject, article, reading, set())

    assert result.relevance == expected


def test_nationality_can_supply_the_location_match_when_city_is_omitted():
    from aml_agent.agents.media import match_article

    subject = person("P", "Mira Holt")
    article, reading = story(city=None, nationality="Ireland")

    result = match_article(subject, article, reading, set())

    assert result.relevance == "relevant"


@pytest.mark.parametrize(
    ("subject", "details", "unresolved"),
    [
        pytest.param(company("C", "Vale Ltd"), {}, True, id="name-only"),
        pytest.param(company("C", "Vale Ltd"), {"number": "OTHER"}, False, id="different-registration"),
        pytest.param(company("C", "Vale Ltd"), {"region": "Canada"}, False, id="different-region"),
        pytest.param(person("P", "Mira Holt"), {"nationality": "Canada"}, True, id="location-alone"),
        pytest.param(
            person("P", "Mira Holt"),
            {"nationality": "Canada", "associate": "Amber Ltd"},
            False,
            id="two-conflicting-identifiers",
        ),
    ],
)
def test_article_distinguishes_missing_from_conflicting_identifiers(subject, details, unresolved):
    from aml_agent.agents.media import match_article, unresolved_lead

    article, reading = story(kind=subject.type, name=subject.name.text, age=None, city=None, **details)
    result = match_article(subject, article, reading, set())

    assert unresolved_lead(result) is unresolved


# ---------- configured thresholds ----------
def test_match_article_honors_configured_age_tolerance():
    from aml_agent.agents.media import match_article

    subject = person("P", "Mira Holt")
    article, reading = story(age=44, city="Dublin", published="2026-05-15")

    result = match_article(subject, article, reading, set(), age_tolerance=1)

    assert result.relevance == "relevant"


def test_match_article_honors_configured_min_identifiers_for_person():
    from aml_agent.agents.media import match_article

    subject = person("P", "Mira Holt")
    article, reading = story(age=43, city="Dublin", associate=None, published="2026-05-15")

    result = match_article(subject, article, reading, set(), min_identifiers=3)

    assert result.relevance == "discounted"


def test_match_article_honors_configured_min_identifiers_for_company():
    from aml_agent.agents.media import match_article

    subject = company("C", "Tern Power")
    article, reading = story(kind="company", name="Tern Power", region="Ireland")

    result = match_article(subject, article, reading, set(), min_identifiers=3)

    assert result.relevance == "discounted"
