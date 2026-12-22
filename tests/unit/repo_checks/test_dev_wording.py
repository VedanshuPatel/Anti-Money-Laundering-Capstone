"""The dev-wording check (test strategy section 7): no run of five dev words in src/ or config/prompts/."""

import pytest
from repo_checks.dev_wording import check_repository, check_text, dev_runs

DEV = ["The quick brown fox jumps over one lazy dog."]
POLICY = ["Make at most three attempts in total for the same search."]


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("quick brown fox jumps over", id="plain"),
        pytest.param("QUICK, brown; fox - jumps (over)", id="case-and-punctuation"),
        pytest.param('"quick brown "\n    "fox jumps over"', id="split-across-lines"),
        pytest.param("quick brown\\nfox jumps over", id="escaped-newline"),
    ],
)
def test_check_text_five_consecutive_dev_words_are_reported(text):
    problems = check_text(text, "planted.py", dev_runs(DEV, POLICY))

    assert problems == ["planted.py:1: dev wording: quick brown fox jumps over"]


def test_check_text_four_consecutive_dev_words_are_not_reported():
    problems = check_text("quick brown fox jumps high", "ordinary.py", dev_runs(DEV, POLICY))

    assert problems == []


def test_check_text_quoted_policy_sentence_is_not_reported():
    dev = [f"The analyst wrote: {POLICY[0]}"]

    problems = check_text(POLICY[0], "settings.toml", dev_runs(dev, POLICY))

    assert problems == []


def test_check_text_reports_the_line_of_the_first_word():
    problems = check_text("ordinary\nquick brown fox jumps over", "planted.py", dev_runs(DEV, POLICY))

    assert problems == ["planted.py:2: dev wording: quick brown fox jumps over"]


def test_check_repository_has_no_dev_wording():
    problems = check_repository()

    assert problems == []
