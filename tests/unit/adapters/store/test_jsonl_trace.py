"""The trace files in a run folder (docs/architecture.md section 9). What every sink does is in the shared suite."""

import pytest

from aml_agent.adapters.store.jsonl_trace import JsonlTraceSink
from tests.contract.suites.samples import trace_entry


def _names(folder):
    return sorted(path.name for path in folder.rglob("*") if path.is_file())


# ---------- files ----------
def test_trace_write_creates_the_folder_when_it_is_missing(tmp_path):
    JsonlTraceSink(tmp_path / "run" / "traces").write(trace_entry())

    assert _names(tmp_path) == ["ALR-W001.jsonl"]


def test_trace_write_puts_each_entry_on_one_line_when_its_output_has_line_breaks(tmp_path):
    entry = trace_entry().model_copy(update={"output": "first\nsecond\u2028third"})

    JsonlTraceSink(tmp_path).write(entry)

    assert (tmp_path / "ALR-W001.jsonl").read_bytes().count(b"\n") == 1


def test_trace_write_after_a_restart_keeps_the_earlier_entries(tmp_path):
    JsonlTraceSink(tmp_path).write(trace_entry(step="flow"))

    JsonlTraceSink(tmp_path).write(trace_entry(step="ownership"))

    assert (tmp_path / "ALR-W001.jsonl").read_bytes().count(b"\n") == 2


@pytest.mark.parametrize("alert_id", ["../outside", "a/b", "..", "a\\b"], ids=["parent", "slash", "dots", "backslash"])
def test_trace_write_alert_id_that_looks_like_a_path_stays_in_the_folder(tmp_path, alert_id):
    folder = tmp_path / "traces"

    JsonlTraceSink(folder).write(trace_entry(alert_id=alert_id))

    assert [path.parent for path in tmp_path.rglob("*") if path.is_file()] == [folder]


# ---------- reading back ----------
def test_trace_entries_come_back_as_written(tmp_path):
    sink = JsonlTraceSink(tmp_path)
    sink.write(trace_entry(step="flow"))
    sink.write(trace_entry(step="ownership"))

    assert [entry.step for entry in sink.entries("ALR-W001")] == ["flow", "ownership"]


def test_trace_entries_of_an_alert_never_written_are_none(tmp_path):
    assert JsonlTraceSink(tmp_path).entries("ALR-W404") == ()


def test_trace_line_cut_off_by_a_stopped_run_is_left_out(tmp_path):
    sink = JsonlTraceSink(tmp_path)
    sink.write(trace_entry(step="flow"))
    with (tmp_path / "ALR-W001.jsonl").open("ab") as file:
        file.write(b'{"alert_id": "ALR-W0')

    assert [entry.step for entry in sink.entries("ALR-W001")] == ["flow"]
