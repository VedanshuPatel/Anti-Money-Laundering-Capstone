"""Company suffixes broaden only the media queries (plan §6.4)."""

import pytest

from aml_agent.adapters.fakes import FakeBankGateway, FakeModelClient, WorldBuilder
from aml_agent.agents.articles import ArticleReader
from aml_agent.contracts import ConfigInvalid, UntrustedText
from tests.unit.agents._articles import story
from tests.unit.agents._screening import company, exercise, party, person
from tests.unit.agents._writing import PROMPTS


def _reader(model):
    return ArticleReader(model, PROMPTS, UntrustedText(text="News rules", source_id="POL-SCREEN-2026"))


async def _queries(*entities):
    world = WorldBuilder()
    bank = FakeBankGateway(world.build())
    requests = [party(item, checks=("media",), role="path_entity") for item in entities]

    await exercise(world, requests, entities, reader=_reader(FakeModelClient({})), bank=bank)

    return [call.args[0] for call in bank.calls if call.method == "search_media"]


@pytest.mark.parametrize(
    ("name", "stem"),
    [
        pytest.param("Elm Tools GmbH", "Elm Tools", id="germany"),
        pytest.param("Elm Tools, s.A.r.L.", "Elm Tools", id="dotted"),
        pytest.param("Elm Tools S. A. R. L.", "Elm Tools", id="spaced-initials"),
        pytest.param("Elm Tools Pte. Ltd.", "Elm Tools", id="singapore"),
        pytest.param("Elm Tools (Pty) Ltd", "Elm Tools", id="south-africa"),
        pytest.param("Elm Tools, PVT. LTD.", "Elm Tools", id="india"),
        pytest.param("Elm Tools P.L.L.C.", "Elm Tools", id="professional"),
        pytest.param("Elm Tools Limited Liability Partnership", "Elm Tools", id="longest"),
        pytest.param("Elm Tools Public Limited Company", "Elm Tools", id="full-public"),
        pytest.param("Elm Tools Co., Ltd.", "Elm Tools", id="compound"),
        pytest.param("Elm Tools,Inc.", "Elm Tools", id="no-space"),
        pytest.param("Elm Tools (Pvt.) Limited", "Elm Tools", id="parenthesized-private"),
        pytest.param("Elm Tools FZ-LLC", "Elm Tools", id="free-zone"),
        pytest.param("Elm Tools L.L.P.", "Elm Tools", id="dotted-llp"),
        pytest.param("Elm Tools\u00a0PTY   LTD.", "Elm Tools", id="spacing"),
        pytest.param("Elm Tools Limited Ltd", "Elm Tools Limited", id="one-suffix-only"),
        pytest.param("Smith & Sons #1+ Ltd.", "Smith & Sons #1+", id="preserve-stem"),
        pytest.param("Acme Inc.", "Acme", id="distinctive-single-word"),
        pytest.param("First Harbor Trust Company", "First Harbor", id="distinctive-compound"),
    ],
)
async def test_media_search_queries_registered_name_then_one_stem(name, stem):
    target = company("C", name)

    queries = await _queries(target)

    assert queries == [name, stem]


@pytest.mark.parametrize(
    "name",
    [
        "Elm Ltd Works",
        "Elm Holdings",
        "Elm Trust",
        "Elm Fund",
        "Elm Group",
        "Magnetsarl",
        "A Pte Ltd",
        "Pte Ltd",
        "GmbH Elm",
        "Elm GmbH & Co. KG",
        "Elm BV",
        "Elm S.A.",
        "Elm AG",
    ],
)
async def test_media_search_preserves_ordinary_words_and_unusable_stems(name):
    target = company("C", name)

    queries = await _queries(target)

    assert queries == [name]


@pytest.mark.parametrize(
    "name",
    [
        pytest.param("The Trust Company", id="article"),
        pytest.param("First National Association", id="ordinal"),
        pytest.param("GLOBAL, Ltd.", id="generic-descriptor"),
        pytest.param("aNd Inc.", id="conjunction"),
    ],
)
async def test_media_search_common_word_stem_queries_only_the_registered_name(name):
    target = company("C", name)

    queries = await _queries(target)

    assert queries == [name]


async def test_media_search_never_strips_a_persons_name():
    target = person("P", "Mira Co")

    queries = await _queries(target)

    assert queries == ["Mira Co"]


async def test_media_search_shares_one_case_insensitive_stem_query():
    firms = [company("A", "Elm Tools GmbH"), company("B", "ELM TOOLS Ltd")]

    queries = await _queries(*firms)

    assert queries == ["Elm Tools GmbH", "Elm Tools", "ELM TOOLS Ltd"]


@pytest.mark.parametrize(
    ("stem", "outcome"),
    [("North Harbor Medical Supply", "relevant"), ("Elm", "discounted")],
    ids=["name-meets-threshold", "short-name-below-threshold"],
)
async def test_media_search_still_compares_the_full_registered_name(stem, outcome):
    target = company("C", stem + " GmbH")
    source, answer = story(name=stem, kind="company", age=None, number=target.registration_id)
    world = WorldBuilder()
    world.article(source.headline.text, source.text.text, published=source.published)
    # The model extracts the article's shorter name. Only the real matching code can decide relevance.
    reader = _reader(FakeModelClient({"article_facts": [answer]}))
    request = party(target, checks=("media",), role="path_entity")

    result = await exercise(world, [request], [target], reader=reader)

    assert result.media_outcome == outcome


def test_media_search_allows_new_suffixes_from_configuration(tmp_path):
    from aml_agent.policy.company_suffixes import load_company_suffixes

    path = tmp_path / "company_suffixes.toml"
    path.write_text('suffixes = ["Test Company Form"]\n')

    rules = load_company_suffixes(path)

    assert rules.stem("Elm TEST COMPANY FORM") == "Elm"


@pytest.mark.parametrize("bad", ["", "x", "...", "  ", ".*"], ids=["empty", "single", "dots", "space", "pattern"])
def test_media_search_rejects_unsafe_suffix_configuration(tmp_path, bad):
    from aml_agent.policy.company_suffixes import load_company_suffixes

    path = tmp_path / "company_suffixes.toml"
    path.write_text(f'suffixes = ["{bad}"]\n')

    with pytest.raises(ConfigInvalid):
        load_company_suffixes(path)


@pytest.mark.parametrize("values", ["[]", '["Ltd", "L.T.D."]'], ids=["empty", "same-normalised-ending"])
def test_suffix_file_needs_a_nonempty_set_of_distinct_endings(tmp_path, values):
    from aml_agent.policy.company_suffixes import load_company_suffixes

    path = tmp_path / "company_suffixes.toml"
    path.write_text(f"suffixes = {values}\n")

    with pytest.raises(ConfigInvalid):
        load_company_suffixes(path)
