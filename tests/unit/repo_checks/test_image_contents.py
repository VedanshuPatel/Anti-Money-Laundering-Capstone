"""The image holds src/ and config/ only (ADR 0007), so the running system can't open the dev data or the labels."""

import pytest
from repo_checks.image_contents import check_paths

EXPECTED = ["app/", "app/src/aml_agent/app.py", "app/config/run.toml", "app/runs/", "opt/venv/bin/python"]


def test_check_paths_expected_image_has_no_problem():
    problems = check_paths(EXPECTED)

    assert problems == []


@pytest.mark.parametrize("folder", ["data", "feedback", "tests", "evals", "docs", ".git"])
def test_check_paths_other_folder_in_app_is_reported(folder):
    problems = check_paths([*EXPECTED, f"app/{folder}/file.txt"])

    assert problems == [f"app/{folder} is in the image"]


@pytest.mark.parametrize("name", ["dataset.json", "dev_labels.json", ".env"])
def test_check_paths_forbidden_file_outside_app_is_reported(name):
    problems = check_paths([*EXPECTED, f"srv/{name}"])

    assert problems == [f"srv/{name} is in the image"]


def test_check_paths_library_tests_folder_is_not_reported():
    problems = check_paths([*EXPECTED, "opt/venv/lib/python3.12/site-packages/library/tests/test_a.py"])

    assert problems == []


@pytest.mark.parametrize("missing", ["app/src", "app/config"])
def test_check_paths_missing_required_folder_is_reported(missing):
    paths = [path for path in EXPECTED if not path.startswith(missing)]

    problems = check_paths(paths)

    assert problems == [f"{missing} is missing from the image"]
