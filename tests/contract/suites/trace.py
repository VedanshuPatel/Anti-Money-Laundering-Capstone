"""What every TraceSink does. Fixtures: `sink`, and `read_back(alert_id)` returning that alert's entries."""

from tests.contract.suites.samples import trace_entry


class TraceSinkSuite:
    def test_trace_entries_come_back_in_the_order_written(self, sink, read_back):
        sink.write(trace_entry(step="flow"))
        sink.write(trace_entry(step="ownership"))

        assert [entry.step for entry in read_back("ALR-W001")] == ["flow", "ownership"]

    def test_trace_entry_comes_back_unchanged(self, sink, read_back):
        sink.write(trace_entry())

        assert read_back("ALR-W001") == [trace_entry()]

    def test_trace_keeps_each_alert_apart(self, sink, read_back):
        sink.write(trace_entry(alert_id="ALR-W001"))
        sink.write(trace_entry(alert_id="ALR-W002"))

        assert [entry.alert_id for entry in read_back("ALR-W002")] == ["ALR-W002"]

    def test_trace_of_an_alert_never_written_is_empty(self, sink, read_back):
        assert read_back("ALR-W404") == []
