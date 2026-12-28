"""BP-14: the fixture alerts, their labels and the harness that scores them."""

import datetime as dt
import json
import sqlite3
import tomllib
from dataclasses import replace

import pytest
from evals.fixtures.__main__ import main
from evals.fixtures.faults import Fault, Kind
from evals.fixtures.harness import fixture_book, run_fixtures, score, write_world
from repo_checks.dev_wording import dev_runs

from aml_agent.contracts import RecordingMissing
from tests.contract._docs import REPO_ROOT

BOOK = fixture_book()
WORLD = BOOK.world.build()
LABELS = {item.alert_id: item.label for item in BOOK.fixtures}
DEV = json.loads((REPO_ROOT / "data" / "dev" / "dataset.json").read_text(encoding="utf-8"))
REASON_CODES = {
    "payee_authority",
    "round_tripping",
    "undisclosed_related_party",
    "funnel_activity",
    "sanctions_exposure",
    "listed_party_interest",
    "adverse_media",
    "screening_unavailable",
}
CODE_ONLY = [item for item in BOOK.fixtures if not item.needs_model]
EACH = [pytest.param(item, id=item.fixture_id) for item in BOOK.fixtures]


class NoReader:
    """No answer of a real model is saved."""

    async def complete(self, call):
        raise RecordingMissing("none")


def _texts(world):
    """Everything a writer could have copied: documents, articles and alert narratives."""
    articles = [article[field] for article in world["media"].values() for field in ("headline", "text")]
    return [*world["documents"].values(), *articles, *(alert["narrative"] for alert in world["alerts"])]


def _fixture(fixture_id):
    return next(item for item in BOOK.fixtures if item.fixture_id == fixture_id)


def _names(world):
    return {entity["name"].casefold() for entity in world["entities"].values()}


def _entry(alert_id, label):
    """An entry that gives the expected answer. Each citation quotes the start of its source."""
    articles = {article_id: article["text"] for article_id, article in WORLD["media"].items()}
    texts = WORLD["policies"] | WORLD["documents"] | articles
    quotes = {source_id: text[:30] for source_id, text in texts.items()}
    return {
        **{field: label[field] for field in label if field != "evidence_groups"},
        "alert_id": alert_id,
        "citations": [
            {"source_id": group[0], "claim": "The procedure applies.", "quote": quotes[group[0]]}
            for group in label["evidence_groups"]
        ],
        "follow_ups": [
            {"reason": reason, "question": "Can the team check this reason?"} for reason in label["reasons"]
        ],
        "narrative": "The analyst reads this note. " * 10,
    }


def _scored(tmp_path, entries):
    """What the harness says of these entries, by fixture."""
    folder = tmp_path / "run"
    write_world(BOOK, folder)
    (folder / "submissions.json").write_text(json.dumps(entries), encoding="utf-8")
    return {result.fixture.alert_id: result for result in score(folder, BOOK.fixtures)}


# ---------- the labels and the world ----------
def test_fixture_ids_are_unique():
    ids = [item.fixture_id for item in (*BOOK.fixtures, *BOOK.on_hold)]

    assert len(ids) == len(set(ids))


def test_fixture_book_escalates_changed_bank_details_without_an_invoice():
    fixture = _fixture("A-12a")

    assert (fixture.needs_model, fixture.label["disposition"], fixture.label["reasons"]) == (
        True,
        "escalate",
        ["payee_authority"],
    )


@pytest.mark.parametrize("fixture", EACH)
def test_label_uses_only_the_contract_reason_codes(fixture):
    assert set(fixture.label["reasons"]) <= REASON_CODES


@pytest.mark.parametrize("fixture", EACH)
def test_label_escalates_exactly_when_it_has_a_reason(fixture):
    assert fixture.label["disposition"] == ("escalate" if fixture.label["reasons"] else "close")


@pytest.mark.parametrize("fixture", EACH)
def test_fixture_names_only_settings_that_exist(fixture):
    table = tomllib.loads((REPO_ROOT / "config" / "settings_table.toml").read_text(encoding="utf-8"))
    known = {name for policy in ("POL-ALERT-2026", "POL-SCREEN-2026") for name in table["editions"][policy]["values"]}

    assert set(fixture.settings) <= known


def test_world_repeats_no_five_words_of_a_dev_document():
    policies = WORLD["policies"].values()

    assert dev_runs(_texts(WORLD), policies) & dev_runs(_texts(DEV), policies) == set()


def test_world_shares_no_name_with_dev():
    assert _names(WORLD) & _names(DEV) == set()


def test_world_gives_every_party_its_own_name():
    names = [entity["name"] for entity in WORLD["entities"].values()]

    assert len(names) == len(set(names))


def test_world_gives_every_alert_its_own_customer():
    customers = [alert["customer_id"] for alert in WORLD["alerts"]]

    assert len(customers) == len(set(customers))


def test_world_gives_every_group_its_own_ids():
    """A recording holds IDs, so a new alert in one group must not move those of another."""
    ids = [_fixture(first).alert_id for first in ("T-02a", "S-01a", "G-01", "A-00", "O-03", "M-00a", "U-01a", "I-01")]

    assert len({alert_id[: len("ALR-F1")] for alert_id in ids}) == len(ids)


def test_news_fixtures_state_each_directors_exact_age_on_publication_date():
    """M-06 intentionally prints an age one year off (OP-15); every other person report must match BORN."""
    import re

    from evals.fixtures.news import BORN, REPORTS, REWORDED

    born = dt.date.fromisoformat(BORN)
    mismatches = {}
    for report in (*REPORTS, *REWORDED):
        if report.fixture_id == "M-06":
            continue
        for headline, body, published in report.stories:
            pub = dt.date.fromisoformat(published)
            expected_age = pub.year - born.year - ((pub.month, pub.day) < (born.month, born.day))
            ages = [int(age) for age in re.findall(r"\{name\},\s*(\d{2})\b", body)]
            if ages != [expected_age]:
                mismatches[f"{report.fixture_id}:{headline}"] = (expected_age, ages)

    assert mismatches == {}


@pytest.mark.parametrize("fixture", EACH)
def test_fixture_with_a_document_needs_a_model(fixture):
    alert = next(alert for alert in WORLD["alerts"] if alert["alert_id"] == fixture.alert_id)

    assert fixture.needs_model or not any(doc_id in WORLD["documents"] for doc_id in alert["documents"])


# ---------- the harness tells right from wrong ----------
def test_score_passes_every_expected_answer(tmp_path):
    results = _scored(tmp_path, [_entry(alert_id, label) for alert_id, label in LABELS.items()])

    assert [result.wrong for result in results.values()] == [()] * len(LABELS)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("disposition", "close"),
        ("reasons", ["sanctions_exposure"]),
        ("flow_path", ["ENT-00001"]),
        ("beneficial_owners", ["ENT-00001"]),
        ("screening_result", "clear"),
    ],
    ids=["disposition", "reasons", "flow-path", "owners", "screening"],
)
def test_score_fails_an_alert_with_one_wrong_field(tmp_path, field, value):
    fixture = _fixture("S-07b")
    entry = {**_entry(fixture.alert_id, fixture.label), field: value}

    result = _scored(tmp_path, [entry])[fixture.alert_id]

    assert result.wrong[0] == f"{field}: expected {fixture.label[field]}, got {value}"


def test_score_fails_an_alert_with_no_entry(tmp_path):
    results = _scored(tmp_path, [])

    assert {result.wrong for result in results.values()} == {("no entry",)}


# ---------- the command ----------
def test_list_shows_a_case_on_hold_with_its_open_point(capsys):
    main(["--list"])

    assert "HOLD  P-06   A threshold in the policy text has changed: waits for OP-34" in capsys.readouterr().out


def test_list_shows_the_expected_answer(capsys):
    main(["--list", "--only", "S-07b"])

    assert "Expected: escalate listed_party_interest" in capsys.readouterr().out


def test_only_with_an_unknown_id_exits_with_code_2():
    with pytest.raises(SystemExit) as stopped:
        main(["--only", "Z-99"])

    assert stopped.value.code == 2


@pytest.mark.parametrize("option", ["--live", "--stability"])
def test_live_option_with_no_case_that_needs_a_model_exits_with_code_2(option):
    with pytest.raises(SystemExit) as stopped:
        main([option, "--only", "T-02"])

    assert stopped.value.code == 2


def test_default_offline_selection_runs_only_code_decided_fixtures():
    from evals.fixtures.__main__ import select_fixtures

    chosen = select_fixtures(BOOK)

    assert chosen == CODE_ONLY


def test_only_selection_keeps_explicit_model_fixture():
    from evals.fixtures.__main__ import select_fixtures

    chosen = select_fixtures(BOOK, only=["A-01a"])

    assert [item.fixture_id for item in chosen] == ["A-01a"]


def test_live_selection_runs_only_model_fixtures():
    from evals.fixtures.__main__ import select_fixtures

    chosen = select_fixtures(BOOK, live=True)

    assert chosen == [item for item in BOOK.fixtures if item.needs_model]


# ---------- the whole agent ----------
def test_fixture_clock_uses_the_date_of_the_recorded_searches():
    from evals.fixtures.harness import FixtureClock

    clock = FixtureClock()

    assert clock.now().date() == dt.date(2026, 12, 23)


@pytest.mark.slow
async def test_real_run_passes_every_fixture_that_code_decides(tmp_path):
    results = await run_fixtures(BOOK, CODE_ONLY, folder=tmp_path / "run", reader=NoReader())

    assert {result.fixture.fixture_id: result.wrong for result in results if not result.passed} == {}


@pytest.mark.slow
async def test_real_run_with_a_lost_receipt_queues_one_review(tmp_path):
    fixture = _fixture("C-05a")

    await run_fixtures(BOOK, [fixture], folder=tmp_path / "run", reader=NoReader())

    with sqlite3.connect(tmp_path / "run" / "service.sqlite") as service:
        assert service.execute("SELECT alert_id FROM reviews").fetchall() == [(fixture.alert_id,)]


@pytest.mark.slow
async def test_real_run_fails_a_case_whose_failure_never_happened(tmp_path):
    fixture = _fixture("T-10b")
    fixture = replace(fixture, faults=(Fault(Kind.TIMEOUT, "GET", "/v1/never-asked", alert_id=fixture.alert_id),))

    (result,) = await run_fixtures(BOOK, [fixture], folder=tmp_path / "run", reader=NoReader())

    assert (result.passed, result.wrong) == (
        False,
        ("the failure never happened: timeout on GET /v1/never-asked",),
    )


@pytest.mark.slow
async def test_real_run_marks_an_alert_with_no_saved_answer_as_not_recorded(tmp_path):
    (result,) = await run_fixtures(BOOK, [_fixture("A-01a")], folder=tmp_path / "run", reader=NoReader())

    assert (result.passed, result.recorded) == (False, False)
