"""The settings table and the rulings: every value has its sentence or its source, or nothing loads (plan §5)."""

import pytest

from aml_agent.contracts import ConfigInvalid
from aml_agent.policy import load_rulings, load_settings_table
from tests.unit.policy._config import CONFIG, RULINGS, TABLE, live_policies

SCREEN_2024 = """
[editions.POL-SCREEN-2024]
family = "screening"
rules = "POL-SCREEN-2024"
[editions.POL-SCREEN-2024.values.match_score_above]
value = 0.9
sentence = "Treat any hit with a similarity score above 0.9 as a match and escalate."
[editions.POL-SCREEN-2024.values.max_attempts]
value = 2
sentence = "Retry a failed search once."
"""


ALERT_2025 = (
    "[editions.POL-ALERT-2025]"
    + (CONFIG / "settings_table.toml")
    .read_text(encoding="utf-8")
    .split("[editions.POL-ALERT-2025]", 1)[1]
    .split("[editions.POL-ALERT-2026]", 1)[0]
)
"""The committed 2025 alert entry, because a table needs both families."""


def _load(tmp_path, text, loader=load_settings_table):
    path = tmp_path / "config.toml"
    path.write_text(text, encoding="utf-8")
    return loader(path)


# ---------- the committed table ----------
def test_every_quoted_sentence_is_in_the_policy_library():
    library = {item.policy_id: item.text.text for item in live_policies()}
    missing = [
        (policy_id, sentence)
        for policy_id, edition in TABLE.editions.items()
        for sentence in edition.sentences
        if sentence not in library[policy_id]
    ]

    assert missing == []


# ---------- what is refused ----------
@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        pytest.param('sentence = "Retry a failed search once."', "", "sentence", id="no-sentence"),
        pytest.param('"Retry a failed search once."', '"  "', "sentence", id="blank-sentence"),
        pytest.param('rules = "POL-SCREEN-2024"', "", "rules", id="no-rule-set"),
        pytest.param('rules = "POL-SCREEN-2024"', 'rules = "POL-SCREEN-2099"', "POL-SCREEN-2099", id="unknown-rules"),
        pytest.param('family = "screening"', 'family = "alert"', "family", id="rules-of-the-other-family"),
        pytest.param("values.max_attempts", "values.max_tries", "max_attempts", id="misspelt-value"),
        pytest.param("value = 2", 'value = "two"', "max_attempts", id="value-of-the-wrong-type"),
        pytest.param("[editions.POL-SCREEN-2024]", "[editions.POL-SCREEN-2024", "TOML", id="not-toml"),
    ],
)
def test_settings_table_with_a_problem_is_refused(tmp_path, old, new, problem):
    assert old in SCREEN_2024

    with pytest.raises(ConfigInvalid, match=problem):
        _load(tmp_path, ALERT_2025 + SCREEN_2024.replace(old, new, 1))


def test_settings_table_missing_file_is_refused(tmp_path):
    with pytest.raises(ConfigInvalid, match="not found"):
        load_settings_table(tmp_path / "none.toml")


# ---------- OP-43: a new edition can use existing rules ----------
def test_edition_may_name_another_editions_rules(tmp_path):
    table = _load(tmp_path, ALERT_2025 + SCREEN_2024.replace("editions.POL-SCREEN-2024", "editions.POL-SCREEN-2027"))

    assert table.editions["POL-SCREEN-2027"].rules == "POL-SCREEN-2024"


# ---------- rulings ----------
@pytest.mark.parametrize("field", ["rule", "source"])
def test_ruling_without_its_rule_or_source_is_refused(tmp_path, field):
    lines = (CONFIG / "rulings.toml").read_text(encoding="utf-8").splitlines()
    first = next(n for n, line in enumerate(lines) if line.startswith(f"{field} ="))

    with pytest.raises(ConfigInvalid, match=field):
        _load(tmp_path, "\n".join(lines[:first] + lines[first + 1 :]), load_rulings)


def test_ruling_with_an_unknown_value_is_refused(tmp_path):
    text = (CONFIG / "rulings.toml").read_text(encoding="utf-8").replace('"inclusive"', '"sometimes"')

    with pytest.raises(ConfigInvalid, match="window_edge"):
        _load(tmp_path, text, load_rulings)


def test_ruling_may_name_its_open_point_and_fixture():
    ruling = RULINGS.authority.ambiguous_date

    assert (ruling.open_point, ruling.fixture) == ("OP-22", "A-13")


def test_authority_rulings_trace_each_policy_choice_to_its_fixture():
    entries = RULINGS.authority.model_dump().values()

    fixtures = {entry["open_point"]: entry["fixture"] for entry in entries}

    assert fixtures == {
        "OP-05": "A-03-no-validity",
        "OP-06": "A-03-last-day",
        "OP-20": "A-06",
        "OP-21": "A-12",
        "OP-22": "A-13",
        "OP-23": "A-09",
        "OP-24": "A-10",
        "OP-31": "A-11",
    }


@pytest.mark.parametrize("table", [ALERT_2025, SCREEN_2024], ids=["no-screening", "no-alert"])
def test_settings_table_requires_both_policy_families(tmp_path, table):
    with pytest.raises(ConfigInvalid, match="no edition"):
        _load(tmp_path, table)
