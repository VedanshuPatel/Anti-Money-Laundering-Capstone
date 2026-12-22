"""The dataset rule (test strategy section 7): nothing under src/ names the dev data or the labels."""

from pathlib import Path

import pytest
from repo_checks.dataset_rule import check_text, check_tree

SRC = Path(__file__).resolve().parents[3] / "src"


@pytest.mark.parametrize(
    "text",
    [
        pytest.param('open("dataset.json")', id="dataset-file"),
        pytest.param('PATH = "data/dev"', id="dev-folder"),
        pytest.param('PATH = "feedback/dev_labels.json"', id="labels"),
        pytest.param('Path("data") / "dev"', id="joined-with-pathlib"),
        pytest.param('os.path.join("data", "dev")', id="joined-with-os-path"),
        pytest.param("# see Dataset.JSON", id="comment-in-capitals"),
    ],
)
def test_check_text_reference_to_dev_data_is_reported(text):
    problems = check_text(text, "planted.py")

    assert len(problems) == 1


def test_check_text_ordinary_code_is_not_reported():
    problems = check_text('dataset_name = health["dataset"]\nfeedback = "none"', "ordinary.py")

    assert problems == []


def test_check_tree_planted_file_is_reported(tmp_path):
    (tmp_path / "planted.toml").write_text('path = "data/dev/dataset.json"', encoding="utf-8")

    problems = check_tree(tmp_path)

    assert problems == ["planted.toml:1: names the dev data or the labels"]


def test_check_tree_repository_source_has_no_breach():
    problems = check_tree(SRC)

    assert problems == []
