"""`submissions.json` holds one object per posted draft, whole or not at all (C-04)."""

import json

import pytest

from aml_agent.runtime.submissions import SubmissionsIncomplete, finish_submissions, write_submissions
from tests.contract.suites.samples import draft

FIRST, SECOND = draft("ALR-W001"), draft("ALR-W002")


def _ids(path):
    return [entry["alert_id"] for entry in json.loads(path.read_text(encoding="utf-8"))]


@pytest.fixture
def path(tmp_path):
    return tmp_path / "run" / "submissions.json"


# ---------- write_submissions ----------
def test_write_submissions_holds_one_entry_per_draft(path):
    write_submissions(path, [FIRST, SECOND])

    assert _ids(path) == ["ALR-W001", "ALR-W002"]


def test_write_submissions_entry_is_the_object_that_was_posted(path):
    write_submissions(path, [FIRST])

    assert json.loads(path.read_text(encoding="utf-8")) == [FIRST.model_dump(mode="json")]


def test_write_submissions_with_no_draft_is_an_empty_list(path):
    write_submissions(path, [])

    assert _ids(path) == []


def test_write_submissions_again_leaves_one_file(path):
    write_submissions(path, [FIRST])

    write_submissions(path, [FIRST, SECOND])

    assert [item.name for item in path.parent.iterdir()] == ["submissions.json"]


def test_write_submissions_never_changes_a_file_that_is_being_read(path):
    write_submissions(path, [FIRST])

    with path.open(encoding="utf-8") as reader:
        write_submissions(path, [FIRST, SECOND])
        read = json.load(reader)

    assert [entry["alert_id"] for entry in read] == ["ALR-W001"]


# ---------- finish_submissions ----------
def test_finish_submissions_with_an_entry_for_every_alert_writes_the_file(path):
    finish_submissions(path, [FIRST, SECOND], {"ALR-W001", "ALR-W002"})

    assert _ids(path) == ["ALR-W001", "ALR-W002"]


@pytest.mark.parametrize(
    ("drafts", "seen", "problem"),
    [
        pytest.param([FIRST], {"ALR-W001", "ALR-W002"}, "no entry: ALR-W002", id="missing"),
        pytest.param([FIRST, SECOND], {"ALR-W001"}, "never seen: ALR-W002", id="unknown"),
        pytest.param([FIRST, FIRST], {"ALR-W001"}, "more than one entry: ALR-W001", id="duplicate"),
    ],
)
def test_finish_submissions_with_a_wrong_set_of_entries_is_refused(path, drafts, seen, problem):
    with pytest.raises(SubmissionsIncomplete, match=problem):
        finish_submissions(path, drafts, seen)


def test_finish_submissions_that_is_refused_still_writes_what_there_is(path):
    with pytest.raises(SubmissionsIncomplete):
        finish_submissions(path, [FIRST], {"ALR-W001", "ALR-W002"})

    assert _ids(path) == ["ALR-W001"]


def test_failed_sync_keeps_the_previous_submission_without_leaving_a_temporary_file(path, monkeypatch):
    import os

    write_submissions(path, [FIRST])

    def full_disk(fd):
        raise OSError("disk full")

    # Fail the operating system sync after the temporary file has been populated.
    monkeypatch.setattr(os, "fsync", full_disk)
    with pytest.raises(OSError, match="disk full"):
        write_submissions(path, [SECOND])

    assert {file.name: _ids(file) for file in path.parent.iterdir()} == {path.name: [FIRST.alert_id]}
